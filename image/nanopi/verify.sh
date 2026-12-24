#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# shellcheck disable=SC2015  # pass/fail/say always return 0, so A && B || C is safe here
# Read-only check of the live board against the image/nanopi tree (task 0062 item 1). Runs as the normal user.
#   ./verify.sh [--with-i2s|--with-i2s-loopback|--with-i2s-slave32]          on the board, from a copy of this tree
#   from the PC:  tools/nano-board/nano-sync-up image/nanopi && ssh nano work/image/nanopi/verify.sh
# Exit code 0 = board matches, 1 = at least one difference. Changes nothing.
set -uo pipefail
HERE=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
I2S=0; [ "${1:-}" = --with-i2s ] && I2S=1
LOOP=0; [ "${1:-}" = --with-i2s-loopback ] && LOOP=1
SLAVE=0; [ "${1:-}" = --with-i2s-slave32 ] && { SLAVE=1; I2S=1; }
FAIL=0
# The checks below are about the user klaus. Run as klaus they look at the own session; run as root they ask
# about klaus explicitly (root's own sudo rights and rtprio limit are not what the tree configures).
if [ "$(id -u)" = 0 ]; then
    sudo_list() { sudo -l -U klaus 2>/dev/null; }
    rtprio() { su - klaus -s /bin/bash -c 'ulimit -r' 2>/dev/null; }
    nicelim() { su - klaus -s /bin/bash -c 'ulimit -e' 2>/dev/null; }
    fifo_ok() { su - klaus -s /bin/bash -c 'chrt -f 80 true' 2>/dev/null; }
    printf 'info  running as root: user checks are made for klaus\n'
else
    sudo_list() { sudo -n -l 2>/dev/null; }
    rtprio() { ulimit -r; }
    nicelim() { ulimit -e; }
    fifo_ok() { chrt -f 80 true 2>/dev/null; }
fi
pass() { printf 'PASS  %s\n' "$*"; }
fail() { printf 'FAIL  %s\n' "$*"; FAIL=1; }

grep -q '^BOARD=nanopineo$' /etc/armbian-release 2>/dev/null && pass "board nanopineo" || fail "not a nanopineo Armbian image"
getent passwd klaus >/dev/null && pass "user klaus" || fail "user klaus missing"

# files/ (root-only files: checked through their effect instead)
while IFS= read -r -d '' src; do
    dst=${src#"$HERE/files"}
    case "$dst" in
        /etc/sudoers.d/*)
            line=$(grep -v '^#' "$src" | sed 's/^klaus ALL=//')
            if sudo_list | grep -qF "${line#*) }"; then pass "$dst (seen in sudo -l)"; else fail "$dst: sudo -l does not show: $line"; fi
            [ -e "$dst" ] && pass "$dst exists" || fail "$dst missing (line may sit in /etc/sudoers instead)" ;;
        *)
            if cmp -s "$src" "$dst"; then pass "$dst"; else fail "$dst differs or missing"; fi ;;
    esac
done < <(find "$HERE/files" -type f -print0 | sort -z)

# effects
for unit in "$HERE"/files/etc/systemd/system/*.service; do
    [ -e "$unit" ] || continue
    u=$(basename "$unit")
    if grep -q '^# apply.sh: install only' "$unit"; then   # the owner switches it: report, do not fail
        printf 'info  unit %s (install only): %s, %s\n' "$u" "$(systemctl is-enabled "$u" 2>/dev/null || true)" "$(systemctl is-active "$u" 2>/dev/null || true)"
        continue
    fi
    systemctl is-enabled -q "$u" 2>/dev/null && pass "unit $u enabled" || fail "unit $u not enabled"
done
while read -r f; do
    case "$f" in ''|'#'*) continue ;; esac
    [ -e "$f" ] && fail "obsolete $f still present (apply.sh removes it)" || pass "obsolete $f absent"
done < "$HERE/obsolete.txt"
case " $(cat /proc/cmdline) " in *" threadirqs "*) fail "threadirqs on the kernel command line (no effect on 6.18.60 armhf, boot WARNING): remove it from extraargs" ;; esac
# DMA controller interrupt (I2S0 DMA): where it is, against i2s-dma-irq.service (task 0065 step 8b)
n=$(awk -F: '/1c02000\.dma-controller/ { gsub(/ /, "", $1); print $1; exit }' /proc/interrupts)
if [ -z "$n" ]; then printf 'info  1c02000.dma-controller not in /proc/interrupts\n'
else
    eff=$(cat "/proc/irq/$n/effective_affinity_list" 2>/dev/null)
    if systemctl is-active -q i2s-dma-irq.service 2>/dev/null; then
        I2S_DMA_IRQ_CPU=2 I2S_DMA_KSOFTIRQD_FIFO=
        [ -r /etc/default/i2s-dma-irq ] && . /etc/default/i2s-dma-irq
        [ "$eff" = "$I2S_DMA_IRQ_CPU" ] && pass "DMA interrupt $n on core $eff (i2s-dma-irq.service active)" || fail "DMA interrupt $n effective affinity ${eff:-?} (service active, want $I2S_DMA_IRQ_CPU)"
        t=$(pgrep -x "ksoftirqd/$I2S_DMA_IRQ_CPU"); pol=$(chrt -p "$t" 2>/dev/null | tr '\n' ' ')
        if [ -n "$I2S_DMA_KSOFTIRQD_FIFO" ]; then
            case "$pol" in *SCHED_FIFO*"priority: $I2S_DMA_KSOFTIRQD_FIFO"*) pass "ksoftirqd/$I2S_DMA_IRQ_CPU SCHED_FIFO $I2S_DMA_KSOFTIRQD_FIFO" ;; *) fail "ksoftirqd/$I2S_DMA_IRQ_CPU: ${pol:-?} (want SCHED_FIFO $I2S_DMA_KSOFTIRQD_FIFO)" ;; esac
        else
            case "$pol" in *SCHED_OTHER*) pass "ksoftirqd/$I2S_DMA_IRQ_CPU SCHED_OTHER" ;; *) fail "ksoftirqd/$I2S_DMA_IRQ_CPU: ${pol:-?} (want SCHED_OTHER)" ;; esac
        fi
    else
        case "$eff" in 0|1|0-1) pass "DMA interrupt $n on core $eff (i2s-dma-irq.service not active)" ;; *) fail "DMA interrupt $n effective affinity ${eff:-?} with i2s-dma-irq.service not active (want cores 0-1)" ;; esac
    fi
    # arm-pmu has one interrupt per core by design; the rest is reported (info), not failed: on 6.18.60 the USB
    # host controllers usb4 / usb5 sit on cores 2 / 3 despite irqaffinity=0-1 (0 counts, no device attached)
    others=$(awk -F: -v n="$n" 'NR > 1 && !/arm-pmu/ { gsub(/ /, "", $1); if ($1 ~ /^[0-9]+$/ && $1 != n) print $1 }' /proc/interrupts |
             while read -r i; do e=$(cat "/proc/irq/$i/effective_affinity_list" 2>/dev/null); case "$e" in ''|0|1|0-1) ;; *) echo "$i:$e($(awk -v i="$i:" '$1 == i { print $(NF) }' /proc/interrupts))" ;; esac; done | tr '\n' ' ')
    [ -z "$others" ] && pass "every other interrupt on cores 0-1" || printf 'info  other interrupts outside cores 0-1 (irq:core(name)): %s\n' "$others"
fi
r=$(rtprio); [ "$r" -ge 80 ] 2>/dev/null && pass "rtprio limit of klaus $r" || fail "rtprio limit of klaus ${r:-?} < 80 (new login needed after the limits file changes)"
n=$(nicelim); [ "$n" -ge 30 ] 2>/dev/null && pass "nice limit of klaus $n (nice -10 allowed; task 0077)" || fail "nice limit of klaus ${n:-?} < 30: nice -10 not allowed (new login needed after the limits file changes; task 0077)"
if command -v chrt >/dev/null && fifo_ok; then pass "SCHED_FIFO 80 allowed for klaus"; else fail "chrt -f 80 refused"; fi
cmdline=" $(cat /proc/cmdline) "
while read -r tok; do
    case "$tok" in ''|'#'*) continue ;; esac
    case "$cmdline" in *" $tok "*) pass "kernel argument $tok" ;; *) fail "kernel argument $tok not in /proc/cmdline (reboot pending?)" ;; esac
done < "$HERE/kernel-args.txt"
gov=$(sed -n 's/^GOVERNOR=//p' "$HERE/files/etc/default/cpufrequtils")
for c in /sys/devices/system/cpu/cpu[0-9]*/cpufreq/scaling_governor; do
    g=$(cat "$c"); n=$(echo "$c" | grep -o 'cpu[0-9][0-9]*' | head -1)
    [ "$g" = "$gov" ] && pass "$n governor $g, $(cat "${c%/*}/scaling_cur_freq") kHz" || fail "$n governor $g (want $gov)"
done
# modem hardware profile (task 0072): /etc/default/modem as in the tree, the value a known preset name. The list is
# hard-coded (verify.sh runs on the board, no Python from the repo); tests/test_image_modem_default_0072.py keeps it equal to tnc.hwprofile.PRESETS.
KNOWN_HW_PROFILES="protocol sdr-dev hackrf sdr-dev-stamped sdr-dev-burststart sdr-dev-stream h3_batch_neon h3_batch_scalar h3_streaming h3_unknown_peer"
if [ -f /etc/default/modem ]; then
    mp=$(sed -n 's/^MODEM_HW_PROFILE=//p' /etc/default/modem | tail -n 1)
    case " $KNOWN_HW_PROFILES " in *" $mp "*) [ -n "$mp" ] && pass "/etc/default/modem MODEM_HW_PROFILE=$mp (known preset)" || fail "/etc/default/modem: MODEM_HW_PROFILE empty" ;; *) fail "/etc/default/modem: MODEM_HW_PROFILE=${mp:-?} is not a known preset ($KNOWN_HW_PROFILES)" ;; esac
    cmp -s "$HERE/files/etc/default/modem" /etc/default/modem && pass "/etc/default/modem as in the tree" || fail "/etc/default/modem differs from files/etc/default/modem"
else
    fail "/etc/default/modem missing (apply.sh installs it from files/)"
fi
while read -r name scope _; do
    case "$name" in ''|'#'*) continue ;; esac
    [ "$scope" = i2s ] && [ "$I2S" = 0 ] && [ "$LOOP" = 0 ] && continue
    dpkg-query -W -f='${Status}' "$name" 2>/dev/null | grep -q 'install ok installed' && pass "package $name" || fail "package $name missing"
done < "$HERE/packages.txt"
# which I2S overlay is configured (reported always; checked in depth when the option names it)
uo=$(sed -n 's/^user_overlays=//p' /boot/armbianEnv.txt 2>/dev/null | tail -n 1)
case " $uo " in
    *" sx1255-i2s0-slave32 "*) printf 'info  I2S overlay active in armbianEnv.txt: sx1255-i2s0-slave32 (SX1255 chip = clock master, H3 slave, 32-bit slots, 150 kS/s; needs the HAT)\n' ;;
    *" sx1255-i2s0-loopback "*) printf 'info  I2S overlay active in armbianEnv.txt: sx1255-i2s0-loopback (H3 master, loopback only)\n' ;;
    *" sx1255-i2s0 "*) printf 'info  I2S overlay active in armbianEnv.txt: sx1255-i2s0 (SX1255, H3 slave)\n' ;;
    *) printf 'info  no I2S overlay in user_overlays\n' ;;
esac
if [ "$I2S" = 1 ] || [ "$LOOP" = 1 ]; then
    if [ "$LOOP" = 1 ]; then ovl=sx1255-i2s0-loopback; elif [ "$SLAVE" = 1 ]; then ovl=sx1255-i2s0-slave32; else ovl=sx1255-i2s0; fi
    [ -f "/boot/overlay-user/$ovl.dtbo" ] && pass "overlay file $ovl.dtbo" || fail "overlay file $ovl.dtbo missing"
    case " $uo " in *" $ovl "*) pass "user_overlays has $ovl" ;; *) fail "user_overlays lacks $ovl" ;; esac
    for other in sx1255-i2s0 sx1255-i2s0-loopback sx1255-i2s0-slave32; do
        [ "$other" = "$ovl" ] && continue
        case " $uo " in *" $other "*) fail "user_overlays also has $other (exclusive)" ;; esac
    done
    [ "$(tr -d '\0' < /proc/device-tree/soc/i2s@1c22000/status 2>/dev/null)" = okay ] && pass "I2S0 okay in the live device tree" || fail "I2S0 not okay in the live device tree"
fi
if [ "$I2S" = 1 ] || [ "$LOOP" = 1 ]; then
    for h in i2s0-regs.sh i2s0-rebind.sh; do
        cmp -s "$HERE/i2s/$h" "/usr/local/sbin/$h" && pass "/usr/local/sbin/$h" || fail "/usr/local/sbin/$h differs or missing"
    done
fi
if [ "$LOOP" = 1 ]; then
    if grep -qs 'loopback' /proc/asound/cards; then pass "ALSA card loopback present (/proc/asound/cards)"
    else fail "ALSA card loopback not in /proc/asound/cards (reboot pending, or snd-soc-test-component not loaded: lsmod | grep test_component)"; fi
    cmp -s "$HERE/i2s/i2s0-loop.sh" /usr/local/sbin/i2s0-loop.sh && pass "/usr/local/sbin/i2s0-loop.sh" || fail "/usr/local/sbin/i2s0-loop.sh differs or missing"
fi
printf 'info  uptime %s, temperature %s m°C\n' "$(uptime -p)" "$(cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null)"
[ "$FAIL" = 0 ] && echo "verify: board matches the tree" || echo "verify: DIFFERENCES (see FAIL lines)"
exit "$FAIL"
