#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# READ-ONLY register dump of I2S0 on the H3 (0x01C22000), task 0064 item 2(b) E5. Writes NO register.
# Run by the OWNER as root WHILE a stream runs (the bus clock of I2S0 is gated otherwise):
#
#   sudo i2s0-regs.sh NAME      -> /tmp/i2s0-regs-NAME.txt (mode 644, readable by klaus)
#
# Skipped on purpose: 0x10 (RX FIFO: a read pops a sample and would corrupt the running stream) and 0x20
# (TX FIFO, write-only). ISTA (0x0C) is read only, never written (its bits are write-1-to-clear).
# TXCNT / RXCNT are read 8 times back to back: both count samples since the driver cleared them at the stream
# start, so their difference (mod the channel count) shows whether TX and RX started in the same slot.
# Offsets from sun4i-i2s.c v6.18 (sun8i/H3 layout) and docs/hardware/h3-manual-notes.md.
set -euo pipefail
BASE=0x01C22000
NAME=${1:-}
case "$NAME" in ''|*/*|-*) sed -n '2,6p' "$0" >&2; exit 2 ;; esac
[ "$(id -u)" = 0 ] || { echo "i2s0-regs.sh needs root (/dev/mem)" >&2; exit 2; }
if [ "${I2S0_REGS_FORCE:-0}" != 1 ] && ! grep -qs 'state: RUNNING' /proc/asound/card*/pcm*/sub*/status; then
    echo "no ALSA stream is RUNNING: start the stream first (I2S0_REGS_FORCE=1 to override)" >&2; exit 2
fi
[ -c /dev/mem ] || { echo "/dev/mem missing" >&2; exit 2; }
OUT=/tmp/i2s0-regs-$NAME.txt
{
    echo "# i2s0-regs $NAME  $(date -u +%Y-%m-%dT%H:%M:%S.%NZ)  uptime_s $(cut -d' ' -f1 /proc/uptime)  boot_id $(cat /proc/sys/kernel/random/boot_id)"
    python3 - "$BASE" <<'PY'
import mmap, os, struct, sys
base = int(sys.argv[1], 16)
fd = os.open("/dev/mem", os.O_RDONLY | os.O_SYNC)
m = mmap.mmap(fd, 4096, mmap.MAP_SHARED, mmap.PROT_READ, offset=base)
rd = lambda off: struct.unpack_from("<I", m, off)[0]
regs = [("CTL", 0x00), ("FMT0", 0x04), ("FMT1", 0x08), ("ISTA", 0x0C), ("FCTL", 0x14), ("FSTA", 0x18),
        ("INT", 0x1C), ("CLKD", 0x24), ("TXCNT", 0x28), ("RXCNT", 0x2C), ("CHCFG", 0x30),
        ("TX0CHSEL", 0x34), ("TX1CHSEL", 0x38), ("TX2CHSEL", 0x3C), ("TX3CHSEL", 0x40),
        ("TX0CHMAP", 0x44), ("TX1CHMAP", 0x48), ("TX2CHMAP", 0x4C), ("TX3CHMAP", 0x50),
        ("RXCHSEL", 0x54), ("RXCHMAP", 0x58)]
for name, off in regs:
    print(f"{name:9s} 0x{off:02X} = 0x{rd(off):08x}")
pairs = [(rd(0x28), rd(0x2C)) for _ in range(8)]
for i, (t, r) in enumerate(pairs):
    print(f"cnt{i} TXCNT {t} RXCNT {r} TX-RX {t - r} (TX-RX) mod 2 = {(t - r) % 2}")
PY
    echo "# ALSA status"
    for s in /proc/asound/card*/pcm*/sub*/status; do echo "## $s"; cat "$s"; done
    echo "# interrupts"; grep -E 'CPU0|dma|i2s' /proc/interrupts
    echo "# dmesg (last I2S / DMA / ASoC lines)"; dmesg | grep -i -E 'i2s|dma|asoc|snd|loopback' | tail -n 20
} > "$OUT"
chmod 644 "$OUT"
echo "wrote $OUT"
