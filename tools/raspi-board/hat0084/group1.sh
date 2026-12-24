#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0084 group 1 (SPI and chip alive). Cabling: J1 terminated 50 ohm, J2 unconnected. Needs apply.sh --with-hat applied, reboot, new login
# (/dev/spidev0.0, groups spi and gpio). Writes SPI registers and pulses GPIO5 (RESET); the chip's TX stays off (the tool's TX guard is NOT overridden:
# no --allow-tx anywhere in this script).
#   tools/raspi-board/raspi-run --sync tools/raspi-board/hat0084 --sync tools/sx1255_ctl.py hat0084_group1 bash tools/raspi-board/hat0084/group1.sh
# Nothing here is timed on the product cores (SPI at 1 MHz on the bookkeeping cores): no Placement line needed.
set -u
. "$(dirname "$(readlink -f "$0")")/lib.sh"
echo "#info date $(date -Is)"; echo "#info vcgencmd_throttled $(vcgencmd get_throttled 2>&1)"
if [ -e /dev/spidev0.0 ] && [ -r /dev/spidev0.0 ] && [ -w /dev/spidev0.0 ]; then item spidev PASS "/dev/spidev0.0 accessible"
else item spidev FAIL "/dev/spidev0.0 missing or not accessible for klaus (group spi, reboot, new login?)"; finish group1; exit 1; fi
[ -e /dev/spidev0.1 ] && item one_cs INFO "/dev/spidev0.1 exists too (two chip selects; CE0 is the HAT's)" || item one_cs PASS "one chip select"

# cabled test frequency (owner 2026-12-05): inside the passband of X1 (428-432 MHz); 437.700 MHz only for on-air tests
FREQ_MHZ=${FREQ_MHZ:-430.0}
ctl reset;                          [ "$CTL_RC" = 0 ] && item reset PASS "GPIO5 pulse done" || item reset FAIL "rc $CTL_RC: $(printf '%s' "$CTL_OUT" | cut -c1-200)"
ctl read VERSION
v=$(jf 'd["registers"][0]["value"]')
[ "$CTL_RC" = 0 ] && [ "$v" = 17 ] && item version PASS "VERSION 0x11" || item version FAIL "VERSION $v (want 17 = 0x11), rc $CTL_RC"
ctl rwcheck;                        [ "$CTL_RC" = 0 ] && item rwcheck PASS "pattern written, read back, restored ($(jf 'd["register"]'))" || item rwcheck FAIL "rc $CTL_RC: $(printf '%s' "$CTL_OUT" | cut -c1-200)"
ctl status
[ "$(jf 'd["status"]["xosc_ready"]')" = 1 ] && item xosc_ready PASS "STAT.xosc_ready 1" || item xosc_ready FAIL "STAT.xosc_ready $(jf 'd["status"]["xosc_ready"]'): $(printf '%s' "$CTL_OUT" | cut -c1-200)"
ctl freq --rx "$FREQ_MHZ" --tx "$FREQ_MHZ"
[ "$CTL_RC" = 0 ] && item freq PASS "FRF words $(jf 'd["freq"]["rx"]["regs"]') (actual $(jf 'd["freq"]["rx"]["actual_hz"]') Hz)" || item freq FAIL "rc $CTL_RC: $(printf '%s' "$CTL_OUT" | cut -c1-200)"
# the synthesisers run only with their front end enabled: RX now (MODE ref + rx = 0x03); the TX PLL needs MODE.tx_enable, which stays 0
# until group 4 (task 0084 rules), so its lock is checked there
ctl write MODE 0x03;                [ "$CTL_RC" = 0 ] || item rx_enable FAIL "rc $CTL_RC: $(printf '%s' "$CTL_OUT" | cut -c1-200)"
sleep 1
ctl status
[ "$(jf 'd["status"]["pll_lock_rx"]')" = 1 ] && item pll_lock_rx PASS "RX PLL locked at $FREQ_MHZ MHz (MODE 0x03)" || item pll_lock_rx FAIL "RX PLL not locked with MODE 0x03 ($(jf 'd["status"]'))"
item pll_lock_tx INFO "not checked: needs MODE.tx_enable (group 4); now $(jf 'd["status"]["pll_lock_tx"]')"
# the on-air frequency as well (RX synthesiser only), then back to the cabled frequency
ctl freq --rx 437.7; sleep 1; ctl status
[ "$(jf 'd["status"]["pll_lock_rx"]')" = 1 ] && item pll_lock_rx_437 PASS "RX PLL locked at 437.7 MHz" || item pll_lock_rx_437 FAIL "RX PLL not locked at 437.7 MHz ($(jf 'd["status"]'))"
ctl freq --rx "$FREQ_MHZ"
ctl dump;                           [ "$CTL_RC" = 0 ] && item dump PASS "$(jf 'len(d["registers"])') registers decoded (see log)" || item dump FAIL "rc $CTL_RC"
echo "#dump $CTL_OUT"
# end state: chip TX off. TXFE1 = 0x00 is written by the tool only if it differs (TX guard allows it), MODE tx bits read back
ctl write TXFE1 0x00;               [ "$CTL_RC" = 0 ] || item txfe1_write FAIL "rc $CTL_RC: $(printf '%s' "$CTL_OUT" | cut -c1-200)"
ctl read TXFE1;                     [ "$(jf 'd["registers"][0]["value"] & 0x7f')" = 0 ] && item txfe1_zero PASS "TXFE1 bits 6-0 = 0" || item txfe1_zero FAIL "TXFE1 $(jf 'd["registers"][0]["value"]')"
ctl read MODE
m=$(jf 'd["registers"][0]["value"]')
[ -n "$m" ] && [ $(( m & 0x0c )) = 0 ] && item mode_tx_off PASS "MODE $m: tx_enable 0, driver_enable 0" || item mode_tx_off FAIL "MODE '$m' (TX bits 2-3 not 0 or unreadable)"
finish group1
