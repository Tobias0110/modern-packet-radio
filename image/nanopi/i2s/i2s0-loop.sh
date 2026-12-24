#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Internal loopback of I2S0 on the H3: sets or clears the LOOP bit (bit 3) of I2S/PCM_CTL (offset 0x00 of
# I2S0 at 0x01C22000), which connects SDO0 to SDI inside the SoC (H3 datasheet V1.2, chapter 8.6).
# Run by the OWNER as root (task 0063 item 2a). Needs python3 and /dev/mem (CONFIG_STRICT_DEVMEM is not set
# on the board kernel 6.18.60-current-sunxi, so the region claimed by sun4i-i2s is accessible).
#
#   sudo i2s0-loop.sh status     print CTRL and the LOOP bit
#   sudo i2s0-loop.sh on         set LOOP (read-modify-write of bit 3 only)
#   sudo i2s0-loop.sh off        clear LOOP
#
# Why a helper: sun4i-i2s.c (v6.18) has no mixer control and no device-tree property for LOOP; it never
# names bit 3 (CTRL defines are GL_EN 0, RX_EN 1, TX_EN 2, MODE 5, SDO_EN 8-11, lines 24-32).
# ORDER: the driver keeps CTRL in a flat regmap cache (REGCACHE_FLAT, CTRL not volatile) and rewrites the whole
# register from that cache whenever it changes a field (TX_EN / RX_EN on trigger start and stop, BCLK/LRCK_OUT
# in set_fmt): the cached copy has LOOP = 0, so every such write CLEARS the bit, and so does runtime resume
# (regcache_sync). Therefore: open and START both streams (playback and capture, the duplex handle) first,
# then run "on"; run "off" or just stop. If a stream is stopped or started later, run "on" again.
# The helper refuses while no stream is RUNNING (the I2S bus clock is gated then).
# Limit: it tests the FIFOs, DMA, ALSA ring and xrun path only; no pins, no BCLK/LRCK, no slave mode.
# The loopback needs the card to exist: use it with the loopback overlay (apply.sh --with-i2s-loopback).
set -euo pipefail
BASE=0x01C22000
case "${1:-}" in status|on|off) ;; *) sed -n '2,12p' "$0" >&2; exit 2 ;; esac
[ "$(id -u)" = 0 ] || { echo "i2s0-loop.sh needs root (/dev/mem)" >&2; exit 2; }
# the peripheral's bus clock is gated while no stream is open (runtime PM): a register access then may return
# garbage or stall the bus, so the helper refuses unless a PCM substream is RUNNING (I2S0_LOOP_FORCE=1 overrides)
if [ "${I2S0_LOOP_FORCE:-0}" != 1 ] && ! grep -qs 'state: RUNNING' /proc/asound/card*/pcm*/sub*/status; then
    echo "no ALSA stream is RUNNING: start the duplex stream first (I2S0_LOOP_FORCE=1 to override)" >&2; exit 2
fi
[ -c /dev/mem ] || { echo "/dev/mem missing" >&2; exit 2; }
exec python3 - "$1" "$BASE" <<'PY'
import mmap, os, struct, sys
mode, base = sys.argv[1], int(sys.argv[2], 16)
fd = os.open("/dev/mem", os.O_RDWR | os.O_SYNC)
m = mmap.mmap(fd, 4096, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE, offset=base)
ctrl, = struct.unpack_from("<I", m, 0)
print(f"I2S0 CTRL = 0x{ctrl:08x}  GL_EN={ctrl & 1} RX_EN={ctrl >> 1 & 1} TX_EN={ctrl >> 2 & 1} LOOP={ctrl >> 3 & 1}")
if mode != "status":
    if not ctrl & 1:
        print("warning: GL_EN = 0, the I2S block is not running (no stream open?)", file=sys.stderr)
    new = (ctrl | 8) if mode == "on" else (ctrl & ~8)
    struct.pack_into("<I", m, 0, new)
    ctrl, = struct.unpack_from("<I", m, 0)
    print(f"now  CTRL = 0x{ctrl:08x}  LOOP={ctrl >> 3 & 1}")
PY
