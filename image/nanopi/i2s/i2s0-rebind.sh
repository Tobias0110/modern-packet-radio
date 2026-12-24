#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0065 item 4(a), experiment E6: unbind and bind the I2S0 driver (sun4i-i2s, device 1c22000.i2s) to reset the block
# without a reboot. Root only; run by the owner. Changes nothing but the driver binding (no register write, no setting).
#
# What the rebind does (sound/soc/sunxi/sun4i-i2s.c, v6.18):
#   unbind -> sun4i_i2s_remove(): runtime suspend if active, reset_control_assert() (H3: has_reset = true, the I2S0 bus
#             reset is asserted); devm then unregisters the DAI component and the dmaengine PCM (both DMA channels are
#             released) and frees the regmap with its register cache. The ASoC card "loopback" (simple-audio-card,
#             codec test-component) loses its CPU DAI and is unbound; ALSA card 0 disappears.
#   bind   -> sun4i_i2s_probe(): new regmap (cache from the reset defaults), reset_control_deassert(), runtime PM,
#             DMA PCM and DAI registered again; ASoC re-instantiates the card (snd_soc_try_rebind_card), card "loopback"
#             comes back. Nothing else is touched (HDMI audio and the analog codec are separate devices and drivers).
# Before: no stream may be open (checked: no process holds /dev/snd/pcm*).
#
# Usage: sudo i2s0-rebind.sh        prints the cards before and after, the kernel lines of the rebind; exit 0 = card back
set -u
DEV=1c22000.i2s DRV=/sys/bus/platform/drivers/sun4i-i2s
[ "$(id -u)" = 0 ] || { echo "run with sudo" >&2; exit 2; }
[ -e "$DRV/$DEV" ] || { echo "$DEV is not bound to sun4i-i2s (I2S overlay not active?)" >&2; exit 2; }
open=$(for f in /proc/[0-9]*/fd/*; do l=$(readlink "$f" 2>/dev/null) || continue
        case "$l" in /dev/snd/pcm*) p=${f#/proc/}; p=${p%%/*}; echo "$p($(cat /proc/$p/comm 2>/dev/null)):$l" ;; esac; done | sort -u)
[ -z "$open" ] || { echo "a PCM device is open, stop the stream first: $open" >&2; exit 2; }
echo "#before: $(date -Is) uptime $(cut -d' ' -f1 /proc/uptime)"; cat /proc/asound/cards
mark="i2s0-rebind $(date +%s)"; echo "$mark" > /dev/kmsg
echo "$DEV" > "$DRV/unbind" || { echo "unbind failed" >&2; exit 1; }
sleep 1
[ -e "$DRV/$DEV" ] && { echo "still bound after unbind" >&2; exit 1; }
echo "#unbound; cards now:"; cat /proc/asound/cards
echo "$DEV" > "$DRV/bind" || { echo "bind failed (see dmesg)" >&2; exit 1; }
for _ in $(seq 20); do grep -q loopback /proc/asound/cards && break; sleep 0.5; done
echo "#after bind:"; cat /proc/asound/cards
echo "#kernel lines since the rebind:"; dmesg | sed -n "/$mark/,\$p"
grep -q loopback /proc/asound/cards && { echo "rebind done: card loopback is back"; exit 0; }
echo "card loopback did NOT come back: reboot the board" >&2; exit 1
