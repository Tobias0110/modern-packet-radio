#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# shellcheck disable=SC2015  # pass/fail/say always return 0, so A && B || C is safe here
# Read-only check of the live Raspberry Pi 4 board against the image/raspi tree (task 0078 item 1b). Runs as the normal user (klaus).
#   from the PC:  tools/raspi-board/raspi-sync-up image/raspi && ssh raspi work/image/raspi/verify.sh
# Exit code 0 = board matches, 1 = at least one difference. Changes nothing.
set -uo pipefail
HERE=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
FAIL=0
if [ "$(id -u)" = 0 ]; then
    sudo_list() { sudo -l -U klaus 2>/dev/null; }
    rtprio() { su - klaus -s /bin/bash -c 'ulimit -r' 2>/dev/null; }
    nicelim() { su - klaus -s /bin/bash -c 'ulimit -e' 2>/dev/null; }
    fifo_ok() { su - klaus -s /bin/bash -c 'chrt -f 80 true' 2>/dev/null; }
    groups_of() { id -nG klaus 2>/dev/null; }
    vcg() { su - klaus -s /bin/bash -c 'vcgencmd get_throttled' 2>&1; }
    memlim() { su - klaus -s /bin/bash -c 'ulimit -l' 2>/dev/null; }
    printf 'info  running as root: user checks are made for klaus\n'
else
    sudo_list() { sudo -n -l 2>/dev/null; }
    rtprio() { ulimit -r; }
    nicelim() { ulimit -e; }
    fifo_ok() { chrt -f 80 true 2>/dev/null; }
    groups_of() { id -nG; }
    vcg() { vcgencmd get_throttled 2>&1; }
    memlim() { ulimit -l; }
fi
tree_id() { (cd "$HERE" && find apply.sh verify.sh kernel-args.txt packages.txt files i2s -type f | LC_ALL=C sort | xargs sha256sum | sha256sum | cut -c1-16); }
printf 'info  tree id %s (this copy of image/raspi; the PC prints it with tools/raspi-board/raspi-image-id; apply.sh prints the same)\n' "$(tree_id)"
pass() { printf 'PASS  %s\n' "$*"; }
fail() { printf 'FAIL  %s\n' "$*"; FAIL=1; }

grep -q 'Raspberry Pi 4 Model B' /proc/device-tree/model 2>/dev/null && pass "board $(tr -d '\0' < /proc/device-tree/model)" || fail "not a Raspberry Pi 4 Model B"
getent passwd klaus >/dev/null && pass "user klaus" || fail "user klaus missing"
printf 'info  kernel %s, userland %s\n' "$(uname -r)" "$(dpkg --print-architecture 2>/dev/null)"
if [ -r "/boot/config-$(uname -r)" ]; then
    grep -q '^CONFIG_RT_GROUP_SCHED=y' "/boot/config-$(uname -r)" && fail "CONFIG_RT_GROUP_SCHED=y in this kernel: add rt_group_sched=0 to kernel-args.txt" || pass "CONFIG_RT_GROUP_SCHED not set (rt_group_sched=0 not needed)"
    grep -q '^CONFIG_PREEMPT=y' "/boot/config-$(uname -r)" && pass "CONFIG_PREEMPT=y" || printf 'info  CONFIG_PREEMPT is not y\n'
fi

# files/ (root-only files are checked through their effect instead)
while IFS= read -r -d '' src; do
    dst=${src#"$HERE/files"}
    case "$dst" in
        /etc/sudoers.d/*)
            line=$(grep -v '^#' "$src" | sed 's/^klaus ALL=//')
            if sudo_list | grep -qF "${line#*) }"; then pass "$dst (seen in sudo -l)"; else fail "$dst: sudo -l does not show: $line"; fi ;;
        *)
            if cmp -s "$src" "$dst"; then pass "$dst"; else fail "$dst differs or missing"; fi ;;
    esac
done < <(find "$HERE/files" -type f -print0 | sort -z)
for unit in "$HERE"/files/etc/systemd/system/*.service; do
    [ -e "$unit" ] || continue
    u=$(basename "$unit")
    case "$u" in
        modem.service) continue ;;   # installed but not enabled by design: checked below
    esac
    systemctl is-enabled -q "$u" 2>/dev/null && pass "unit $u enabled" || fail "unit $u not enabled"
done

# limits and scheduling (a new login is needed after the limits file changes)
r=$(rtprio); [ "$r" -ge 80 ] 2>/dev/null && pass "rtprio limit of klaus $r" || fail "rtprio limit of klaus ${r:-?} < 80 (new login needed after the limits file changes)"
n=$(nicelim); [ "$n" -ge 30 ] 2>/dev/null && pass "nice limit of klaus $n (nice -10 allowed)" || fail "nice limit of klaus ${n:-?} < 30: nice -10 not allowed (new login needed)"
if command -v chrt >/dev/null && fifo_ok; then pass "SCHED_FIFO 80 allowed for klaus"; else fail "chrt -f 80 refused"; fi
m=$(memlim); { [ "$m" = unlimited ] || [ "$m" -ge 524288 ] 2>/dev/null; } && pass "memlock limit of klaus $m kB (>= 524288, tasks 0092 D, 0097 F.2: 512 MiB)" || fail "memlock limit of klaus ${m:-?} kB < 524288 (98-klaus-memlock.conf; new login needed)"

# group video and vcgencmd
groups_of | tr ' ' '\n' | grep -qx video && pass "klaus is in group video" || fail "klaus is not in group video (apply.sh adds it; new login needed)"
o=$(vcg)
case "$o" in
    throttled=*) pass "vcgencmd get_throttled works ($o)"
        printf 'info  vcgencmd measure_temp: %s; measure_clk arm: %s\n' "$(vcgencmd measure_temp 2>&1)" "$(vcgencmd measure_clk arm 2>&1)" ;;
    *) fail "vcgencmd get_throttled does not work: $o" ;;
esac

# kernel arguments: /proc/cmdline, the one-line file, the isolated list
cmdline=" $(cat /proc/cmdline) "
while read -r tok; do
    case "$tok" in ''|'#'*) continue ;; esac
    case "$cmdline" in *" $tok "*) pass "kernel argument $tok" ;; *) fail "kernel argument $tok not in /proc/cmdline (not applied, or reboot pending?)" ;; esac
done < "$HERE/kernel-args.txt"
iso=$(cat /sys/devices/system/cpu/isolated 2>/dev/null)
[ "$iso" = 2-3 ] && pass "isolated cores $iso" || fail "isolated cores '${iso}' (want 2-3)"
nl=$(grep -c '[^[:space:]]' /boot/firmware/cmdline.txt 2>/dev/null)
[ "$nl" = 1 ] && pass "/boot/firmware/cmdline.txt is one line" || fail "/boot/firmware/cmdline.txt has ${nl:-?} non-empty lines (must be one)"
while read -r tok; do
    case "$tok" in ''|'#'*) continue ;; esac
    case " $(cat /boot/firmware/cmdline.txt 2>/dev/null) " in *" $tok "*) pass "cmdline.txt has $tok" ;; *) fail "cmdline.txt lacks $tok" ;; esac
done < "$HERE/kernel-args.txt"

# governor
for c in /sys/devices/system/cpu/cpu[0-9]*/cpufreq/scaling_governor; do
    g=$(cat "$c"); n=$(echo "$c" | grep -o 'cpu[0-9][0-9]*' | head -1)
    [ "$g" = performance ] && pass "$n governor $g, $(cat "${c%/*}/scaling_cur_freq") kHz" || fail "$n governor $g (want performance)"
done

# modem hardware profile (task 0080, as image/nanopi task 0072): /etc/default/modem as in the tree, the value a known preset name. The list is
# hard-coded (verify.sh runs on the board, no Python from the repo); tests/test_image_modem_default_0072.py keeps it equal to tnc.hwprofile.PRESETS.
KNOWN_HW_PROFILES="protocol sdr-dev hackrf sdr-dev-stamped sdr-dev-burststart sdr-dev-stream h3_batch_neon h3_batch_scalar h3_streaming h3_unknown_peer pi4_batch_neon pi4_batch_scalar pi4_unknown_peer pi4_hat150"
# # the product profile (owner 2026-12-16, task 0094): tnc.hwprofile.PRODUCT_PRESET, kept equal by tests/test_hw_profiles_0094.py
PRODUCT_HW_PROFILE="pi4_hat150"
# (the content against files/etc/default/modem is checked by the files/ loop above)
if [ -f /etc/default/modem ]; then
    mp=$(sed -n 's/^MODEM_HW_PROFILE=//p' /etc/default/modem | tail -n 1)
    case " $KNOWN_HW_PROFILES " in *" $mp "*) [ -n "$mp" ] && pass "/etc/default/modem MODEM_HW_PROFILE=$mp (known preset)" || fail "/etc/default/modem: MODEM_HW_PROFILE empty" ;; *) fail "/etc/default/modem: MODEM_HW_PROFILE=${mp:-?} is not a known preset ($KNOWN_HW_PROFILES)" ;; esac
    [ "$mp" = "$PRODUCT_HW_PROFILE" ] && pass "/etc/default/modem MODEM_HW_PROFILE is the product profile $PRODUCT_HW_PROFILE" || fail "/etc/default/modem: MODEM_HW_PROFILE=${mp:-?}, the product profile is $PRODUCT_HW_PROFILE (owner 2026-12-16)"
else
    fail "/etc/default/modem missing (apply.sh installs it from files/)"
fi
# effective profile (task 0095 A): what a modem / tool will really use, with the precedence of tnc.server (--hw-profile > environment MODEM_HW_PROFILE >
# /etc/default/modem > built-in protocol). Running tnc.server / modem_server processes of any user are read through /proc (cmdline, environ when readable).
eff_from_values() { # $1 --hw-profile value, $2 environment value, $3 file value -> "name|source"
    if [ -n "$1" ]; then printf '%s|argument --hw-profile' "$1"
    elif [ -n "$2" ]; then printf '%s|environment MODEM_HW_PROFILE' "$2"
    elif [ -n "$3" ]; then printf '%s|/etc/default/modem' "$3"
    else printf 'protocol|built-in protocol'; fi
}
file_profile=$(sed -n 's/^MODEM_HW_PROFILE=//p' /etc/default/modem 2>/dev/null | tail -n 1 | tr -d ' "'"'")
eff_check() { # $1 label, $2 "name|source"
    local n=${2%%|*} src=${2#*|}
    if [ "$n" = "$PRODUCT_HW_PROFILE" ]; then pass "$1 uses $n (from: $src)"
    elif [ "$src" = "argument --hw-profile" ]; then printf 'info  %s uses %s (from: %s, explicit, not the product profile %s)\n' "$1" "$n" "$src" "$PRODUCT_HW_PROFILE"
    else fail "$1 uses $n (from: $src), the product profile is $PRODUCT_HW_PROFILE (set MODEM_HW_PROFILE in /etc/default/modem, apply.sh; unset a stale MODEM_HW_PROFILE in the environment)"; fi
}
nproc_seen=0
for pid in $(pgrep -f 'tnc\.server|modem_server' 2>/dev/null); do
    [ "$pid" = "$$" ] && continue
    [ -r "/proc/$pid/cmdline" ] || continue
    cmd=$(tr '\0' ' ' < "/proc/$pid/cmdline")
    case "$cmd" in *pgrep*|*verify.sh*) continue ;; esac
    case "$cmd" in *tnc.server*|*modem_server*) ;; *) continue ;; esac
    argv=$(tr '\0' '\n' < "/proc/$pid/cmdline")
    a=$(printf '%s\n' "$argv" | awk '$0 == "--hw-profile" {getline; print; exit} /^--hw-profile=/ {sub(/^--hw-profile=/, ""); print; exit}')
    if [ -r "/proc/$pid/environ" ]; then e=$(tr '\0' '\n' < "/proc/$pid/environ" | sed -n 's/^MODEM_HW_PROFILE=//p' | tail -n 1); eenv=""; else e=""; eenv=" (environment not readable: the value may be wrong)"; fi
    nproc_seen=1
    printf 'info  running process %s: %s%s\n' "$pid" "$cmd" "$eenv"
    eff_check "process $pid" "$(eff_from_values "$a" "$e" "$file_profile")"
done
if [ "$nproc_seen" = 0 ]; then
    printf 'info  no tnc.server / modem_server process readable\n'
    eff_check "a tnc.server started now" "$(eff_from_values "" "${MODEM_HW_PROFILE:-}" "$file_profile")"
    printf 'info  a tnc.server started now would use: %s (from: %s; the login environment, else /etc/default/modem, else built-in protocol)\n' "$(eff_from_values "" "${MODEM_HW_PROFILE:-}" "$file_profile" | cut -d'|' -f1)" "$(eff_from_values "" "${MODEM_HW_PROFILE:-}" "$file_profile" | cut -d'|' -f2)"
fi
# modem service (task 0097 F.1): the unit file, its key fields, the program, and, when it runs, profile and placement (read-only: ps, chrt, taskset, /proc)
MU="$HERE/files/etc/systemd/system/modem.service"
if [ -f "$MU" ]; then
    if command -v systemd-analyze >/dev/null; then
        va=$(systemd-analyze verify "$MU" 2>&1 | grep -v -e 'modem-service' -e 'is not executable' || true)
        [ -z "$va" ] && pass "modem.service parses (systemd-analyze verify)" || fail "systemd-analyze verify modem.service: $va"
    else printf 'info  systemd-analyze missing: modem.service syntax not verified\n'; fi
    for key in 'User=klaus' 'CPUAffinity=0-3' 'LimitRTPRIO=80' 'LimitMEMLOCK=' 'Restart=on-failure' 'EnvironmentFile=/etc/default/modem' 'ExecStart=/usr/local/bin/modem-service'; do
        grep -q "^$key" "$MU" && pass "modem.service has $key" || fail "modem.service lacks $key"
    done
    if systemctl is-enabled -q modem.service 2>/dev/null; then printf 'info  modem.service is enabled (starts at boot; the tree installs it not enabled: the owner enabled it)\n'
    else pass "modem.service not enabled (by design until the owner says so)"; fi
    [ -x /usr/local/bin/modem-service ] && pass "/usr/local/bin/modem-service present and executable" || fail "/usr/local/bin/modem-service missing or not executable (task 0098 E.3: apply.sh installs it from files/)"
    mpids=$(pgrep -x modem-service 2>/dev/null || true)
    if [ -z "$mpids" ]; then printf 'info  no modem-service process running\n'; fi
    for pid in $mpids; do
        printf 'info  modem-service pid %s: %s\n' "$pid" "$(ps -o user=,nlwp=,rtprio=,cls=,psr= -p "$pid" 2>&1 | tr -s ' ')"
        if [ -r "/proc/$pid/environ" ]; then
            ep=$(tr '\0' '\n' < "/proc/$pid/environ" | sed -n 's/^MODEM_HW_PROFILE=//p' | tail -n 1)
            [ "$ep" = "$PRODUCT_HW_PROFILE" ] && pass "modem-service $pid uses profile $ep" || fail "modem-service $pid: MODEM_HW_PROFILE=${ep:-?}, the product profile is $PRODUCT_HW_PROFILE"
        else printf 'info  modem-service %s: environment not readable (run verify.sh as klaus or root)\n' "$pid"; fi
        on3=0; bad=0
        for t in /proc/"$pid"/task/*; do
            tid=${t##*/}; aff=$(taskset -cp "$tid" 2>/dev/null | sed 's/.*: //'); pol=$(chrt -p "$tid" 2>/dev/null | tr '\n' ' ')
            printf 'info    thread %s %s affinity %s, %s\n' "$tid" "$(cat "$t/comm" 2>/dev/null)" "$aff" "$pol"
            [ "$aff" = 3 ] && on3=$((on3 + 1))
            case "$pol" in *"priority is "[0-9]*) pr=${pol##*priority is }; pr=${pr%% *}; [ "$pr" -gt 80 ] 2>/dev/null && bad=1 ;; esac
        done
        [ "$on3" -le 1 ] && pass "modem-service $pid: at most one thread pinned to core 3 (the RX core thread alone), $on3 found" || fail "modem-service $pid: $on3 threads pinned to core 3 (RX core thread must be alone)"
        [ "$bad" = 0 ] && pass "modem-service $pid: no thread above real-time priority 80" || fail "modem-service $pid: a thread has real-time priority above 80"
        ml=$(awk '/^Max locked memory/ {print $4}' "/proc/$pid/limits" 2>/dev/null)
        { [ "$ml" = unlimited ] || [ "${ml:-0}" -ge 536870912 ] 2>/dev/null; } && pass "modem-service $pid memlock limit $ml bytes (>= 512 MiB)" || fail "modem-service $pid memlock limit ${ml:-?} bytes < 512 MiB"
    done
else fail "files/etc/systemd/system/modem.service missing from the tree"; fi

# I2S overlay (task 0079 item 3a): the marked block of config.txt, the overlay file against the tree, the card, group audio
CONFIG=/boot/firmware/config.txt
i2s_line=$(awk '$0 ~ /^# image\/raspi I2S begin/ {in_ = 1; next} $0 == "# image/raspi I2S end" {in_ = 0; next} in_ && /^dtoverlay=/' "$CONFIG" 2>/dev/null)
n_i2s=$(printf '%s' "$i2s_line" | grep -c . || true)
if [ -z "$i2s_line" ]; then printf 'info  no I2S overlay in config.txt (apply.sh without an I2S option)\n'
elif [ "$n_i2s" != 1 ]; then fail "more than one I2S overlay line in config.txt: $i2s_line"
else
    ovl=${i2s_line#dtoverlay=}; ovl=${ovl%%,*}
    pass "I2S block in config.txt: $i2s_line"
    if command -v dtc >/dev/null && [ -f "$HERE/i2s/$ovl.dts" ]; then
        t=$(mktemp); dtc -q -@ -I dts -O dtb -o "$t" "$HERE/i2s/$ovl.dts" 2>/dev/null
        cmp -s "$t" "/boot/firmware/overlays/$ovl.dtbo" && pass "overlay $ovl.dtbo matches i2s/$ovl.dts" || fail "overlay $ovl.dtbo differs from i2s/$ovl.dts or missing"
        rm -f "$t"
    fi
    grep -qi okay /proc/device-tree/soc/i2s@7e203000/status 2>/dev/null && pass "PCM block i2s@7e203000 enabled" || fail "PCM block not enabled (reboot pending?)"
    if [ "$ovl" = i2s-loopback ]; then
        groups_of | tr ' ' '\n' | grep -qx audio && pass "klaus is in group audio" || fail "klaus is not in group audio (apply.sh --with-i2s-loopback adds it; new login needed)"
        grep -q '\[i2sloop' /proc/asound/cards 2>/dev/null && pass "ALSA card i2sloop present" || fail "ALSA card i2sloop missing (reboot pending, or the overlay did not load: dmesg)"
        w=$(od -An -tu4 --endian=big /proc/device-tree/soc/sound/simple-audio-card,dai-link@0/cpu/dai-tdm-slot-width 2>/dev/null | tr -d ' ')
        printf 'info  loopback slot width (live tree): %s\n' "${w:-?}"
    fi
fi

# HAT block (task 0084): the second marked block of config.txt; with it: one spidev, groups spi and gpio, the control lines, no master overlay
hat_lines=$(awk '$0 ~ /^# image\/raspi HAT begin/ {in_ = 1; next} $0 == "# image/raspi HAT end" {in_ = 0; next} in_' "$CONFIG" 2>/dev/null | grep -v '^\[all\]$')
hat_id=$(tr -d '\0' 2>/dev/null < /proc/device-tree/hat/product_id)
if [ -z "$hat_lines" ]; then
    printf 'info  no HAT block in config.txt (apply.sh without --with-hat); HAT id on the board: %s\n' "${hat_id:-none}"
    [ "$hat_id" = 0x1255 ] && printf 'info  HAT present: check the I2S block (no i2s-loopback with the HAT)\n'
else
    [ "$hat_lines" = "$(printf 'force_eeprom_read=0\ndtoverlay=spi0-1cs\ngpio=5=ip,pn\ngpio=22,23=ip,pd')" ] && pass "HAT block in config.txt as in apply.sh" || fail "HAT block differs from apply.sh: $(echo "$hat_lines" | tr '\n' ' ')"
    ls /dev/spidev0.0 >/dev/null 2>&1 && pass "/dev/spidev0.0 exists" || fail "/dev/spidev0.0 missing (reboot pending?)"
    ls /dev/spidev0.1 >/dev/null 2>&1 && fail "/dev/spidev0.1 exists: SPI0 has two chip selects (spi0-1cs not in effect; the HAT only has CE0)" || pass "no /dev/spidev0.1 (one chip select)"
    for g in spi gpio; do groups_of | tr ' ' '\n' | grep -qx "$g" && pass "klaus is in group $g" || fail "klaus is not in group $g (apply.sh --with-hat adds it; new login needed)"; done
    if command -v pinctrl >/dev/null; then
        p5=$(pinctrl get 5 2>&1); p22=$(pinctrl get 22 2>&1); p23=$(pinctrl get 23 2>&1)
        case "$p5" in *" ip "*) pass "GPIO5 RESET is an input: $p5" ;; *) fail "GPIO5 RESET is not an input: $p5" ;; esac
        for pp in "$p22" "$p23"; do
            case "$pp" in *" ip "*"pd"*"| lo"*) pass "$pp" ;; *) fail "ALLOW_TX / ALLOW_RX line not input, pull-down and low: $pp" ;; esac
        done
    else fail "pinctrl missing (raspi-utils-core)"; fi
    [ -z "$hat_id" ] && pass "HAT EEPROM blob ignored (force_eeprom_read=0: no /proc/device-tree/hat)" || fail "the firmware still applies the HAT EEPROM (product_id $hat_id): force_eeprom_read=0 not in effect (reboot pending?)"
    grep -q "\[SX1255" /proc/asound/cards 2>/dev/null && fail "the EEPROM's card SX1255 is present (two cards on one I2S block)" || pass "no card SX1255 from the HAT EEPROM"
fi
if [ "$hat_id" = 0x1255 ] || [ -n "$hat_lines" ]; then
    case "$i2s_line" in *i2s-loopback*) fail "i2s-loopback overlay with the HAT (Pi as I2S master against the chip's CLK_OUT: remove with apply.sh --without-i2s)" ;; *) pass "no i2s-loopback overlay with the HAT" ;; esac
    case "$i2s_line" in *sx1255-i2s-slave32*) [ -n "$hat_lines" ] && pass "slave32 overlay with the HAT block" || fail "slave32 overlay without the HAT block" ;; esac
fi

while read -r name scope _; do
    case "$name" in ''|'#'*) continue ;; esac
    [ "$scope" = i2s ] && continue
    [ "$scope" = hat ] && [ -z "$hat_lines" ] && continue
    dpkg-query -W -f='${Status}' "$name" 2>/dev/null | grep -q 'install ok installed' && pass "package $name" || fail "package $name missing"
done < "$HERE/packages.txt"

printf 'info  root file system: %s\n' "$(df -h / | awk 'NR==2 {print $2 " total, " $4 " free, " $5 " used"}')"
free_kb=$(df -Pk / | awk 'NR==2 {print $4}')
[ "$free_kb" -ge 1048576 ] 2>/dev/null && pass "root file system has >= 1 GiB free" || fail "root file system has only $((free_kb / 1024)) MiB free (owner: expand it, 1 GiB at least)"
printf 'info  uptime %s, temperature %s m°C\n' "$(uptime -p)" "$(cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null)"
[ "$FAIL" = 0 ] && echo "verify: board matches the tree" || echo "verify: DIFFERENCES (see FAIL lines)"
exit "$FAIL"
