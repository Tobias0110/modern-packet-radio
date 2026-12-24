#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# shellcheck disable=SC2015  # ok/todo/say always return 0, so A && B || C is safe here
# Apply the image/raspi tree to the running Raspberry Pi OS test board (task 0078 item 1b). Run by the OWNER as root.
# Idempotent: a second run changes nothing. Rules and change table: README.md next to this file. Copy of image/nanopi/apply.sh, adapted.
#
#   sudo ./apply.sh --check        print what would change, change nothing (also runs without root;
#                                  root-only files are then reported as "cannot read")
#   sudo ./apply.sh                apply: user klaus in group video, files/, kernel-args.txt, packages.txt, governor now; modem.service installed + daemon-reload only (never enabled or started)
#   --no-packages                  skip the package step (offline board)
#   --with-i2s-loopback [--slot-width 24]   additionally: the Pi-MASTER LOOPBACK overlay (task 0079 item 3a; jumper header pin 40 ->
#                                  pin 38, no HAT, no SX1255), compiled from i2s/i2s-loopback.dts to /boot/firmware/overlays/, one
#                                  dtoverlay line in a marked block of /boot/firmware/config.txt, klaus in group audio (reboot)
#   --with-i2s-slave32             instead: the SX1255 clock-consumer overlay (i2s/sx1255-i2s-slave32.dts; ONLY with the HAT fitted
#                                  and powered); exclusive with --with-i2s-loopback (refused together: one I2S overlay at a time)
#   --without-i2s                  revert: remove the marked I2S block from config.txt (the .dtbo files stay, unused; reboot)
#   Without an I2S option the I2S block of config.txt is left as it is (reported).
#   --with-hat                     the SX1255 HAT (task 0084): a second marked block in config.txt (`# image/raspi HAT begin ... end`, after [all]):
#                                  force_eeprom_read=0 (the firmware ignores the device-tree blob in the HAT's ID EEPROM: sxxcvr's own,
#                                  it enables SPI0 with two chip selects and a second "SX1255" card; this tree defines both itself),
#                                  dtoverlay=spi0-1cs (SPI0 with ONE chip select, CE0 = GPIO8), gpio=5=ip,pn (RESET released, high-Z),
#                                  gpio=22,23=ip,pd (ALLOW_TX / ALLOW_RX held low: chip TX supply off); klaus in the groups spi and gpio; the
#                                  packages of scope hat (reboot). Backup config.txt.orig-0084.
#   --without-hat                  revert: the block leaves config.txt, klaus leaves spi and gpio (reboot)
#   Refused: --with-i2s-loopback when the HAT is present (/proc/device-tree/hat/product_id = 0x1255; absent once the EEPROM is ignored) or the HAT block is set or given (the Pi as
#   I2S master against the chip's CLK_OUT is a bus contention); --with-hat while the loopback block is in config.txt; --with-i2s-slave32 unless
#   the HAT block is set (or --with-hat is given in the same call); --without-hat while the slave32 block stays.
#   RASPI_ROOT=DIR ./apply.sh --check   test run against a copy of the board's files below DIR (needs DIR/boot/firmware/cmdline.txt;
#                                  skips the board check, the user, group, package and sysfs steps; with it a real apply writes only below DIR)
#
# Backups: <file>.orig-0078 (made once, before the first change of that file). /boot/firmware/cmdline.txt must stay ONE line:
# the script refuses to touch a file with more than one non-empty line and writes the result as one line with one newline.
# Exit code: 0 = nothing to change (or applied), 1 = --check found changes, 2 = usage or refused.
set -euo pipefail
HERE=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
# tree id (task 0095 A): the first 16 hex digits of a sha256 over the tree's files (not README.md). The PC prints the same id (tools/raspi-board/raspi-image-id);
# the owner compares it with the one Claude Code gave before applying, so a stale copy of the tree cannot be applied unseen.
tree_id() { (cd "$HERE" && find apply.sh verify.sh kernel-args.txt packages.txt files i2s -type f | LC_ALL=C sort | xargs sha256sum | sha256sum | cut -c1-16); }
CHECK=0 PKG=1 LOOP=0 SLAVE=0 NOI2S=0 SLOTW=32 HAT=0 NOHAT=0
while [ $# -gt 0 ]; do
    case "$1" in
        --check) CHECK=1 ;;
        --no-packages) PKG=0 ;;
        --with-i2s-loopback) LOOP=1 ;;
        --with-i2s-slave32) SLAVE=1 ;;
        --without-i2s) NOI2S=1 ;;
        --with-hat) HAT=1 ;;
        --without-hat) NOHAT=1 ;;
        --slot-width) shift; SLOTW=${1:-} ;;
        -h|--help) sed -n '2,32p' "$0"; exit 0 ;;
        *) echo "unknown argument: $1" >&2; exit 2 ;;
    esac
    shift
done
if [ $((LOOP + SLAVE + NOI2S)) -gt 1 ]; then
    echo "--with-i2s-loopback, --with-i2s-slave32 and --without-i2s are exclusive (one I2S overlay at a time): refused" >&2; exit 2
fi
case "$SLOTW" in 32|24) ;; *) echo "--slot-width must be 32 or 24: refused" >&2; exit 2 ;; esac
[ "$SLOTW" = 24 ] && [ "$LOOP" = 0 ] && { echo "--slot-width 24 only with --with-i2s-loopback: refused" >&2; exit 2; }
printf 'tree id %s (compare with the id Claude Code gave you)\n' "$(tree_id)"
R=${RASPI_ROOT:-}
if [ -z "$R" ] && [ "$CHECK" = 0 ] && [ "$(id -u)" != 0 ]; then
    echo "apply.sh changes the OS and must run as root (use --check to look without root)" >&2; exit 2
fi
CMDLINE=$R/boot/firmware/cmdline.txt
CONFIG=$R/boot/firmware/config.txt
HAT_BEGIN="# image/raspi HAT begin (apply.sh, task 0084; do not edit by hand)"
HAT_END="# image/raspi HAT end"
HAT_LINES="force_eeprom_read=0
dtoverlay=spi0-1cs
gpio=5=ip,pn
gpio=22,23=ip,pd"
# --- refusals about the HAT (before anything is changed) --------------------------------------------------------
[ "$HAT" = 1 ] && [ "$NOHAT" = 1 ] && { echo "--with-hat and --without-hat are exclusive: refused" >&2; exit 2; }
hat_present=0
if [ -r "$R/proc/device-tree/hat/product_id" ] && [ "$(tr -d '\0' < "$R/proc/device-tree/hat/product_id")" = 0x1255 ]; then hat_present=1; fi
cfg_block() { # $1 begin mark, $2 end mark: the lines of that marked block of config.txt
    [ -f "$CONFIG" ] && awk -v b="$1" -v e="$2" '$0 == b {in_ = 1; next} $0 == e {in_ = 0; next} in_' "$CONFIG" || true; }
hat_block_cfg=$(cfg_block "$HAT_BEGIN" "$HAT_END")
i2s_cfg=$(cfg_block "# image/raspi I2S begin (apply.sh, task 0079; do not edit by hand)" "# image/raspi I2S end" | grep '^dtoverlay=' || true)
hat_block_set=0                                   # the HAT block as it will be after this call
if [ "$HAT" = 1 ] || { [ -n "$hat_block_cfg" ] && [ "$NOHAT" = 0 ]; }; then hat_block_set=1; fi
if [ "$LOOP" = 1 ] && { [ "$hat_present" = 1 ] || [ "$hat_block_set" = 1 ]; }; then
    echo "--with-i2s-loopback refused: the HAT is present or its config block is set (the Pi as I2S master against the chip's CLK_OUT is a bus contention; take the HAT out or use --without-hat first)" >&2; exit 2
fi
if [ "$SLAVE" = 1 ] && [ "$hat_block_set" = 0 ]; then
    echo "--with-i2s-slave32 refused: the HAT block (SPI, RESET, ALLOW_TX / ALLOW_RX lines) is not set; give --with-hat in the same call or first" >&2; exit 2
fi
if [ "$HAT" = 1 ] && [ "$NOI2S" = 0 ] && [ "$SLAVE" = 0 ] && [ "${i2s_cfg%%,*}" = "dtoverlay=i2s-loopback" ]; then
    echo "--with-hat refused: the I2S loopback overlay (Pi = master) is in config.txt; run --without-i2s first or in the same call" >&2; exit 2
fi
if [ "$NOHAT" = 1 ] && [ "$SLAVE" = 0 ] && [ "$NOI2S" = 0 ] && [ "$i2s_cfg" = "dtoverlay=sx1255-i2s-slave32" ]; then
    echo "--without-hat refused: the slave32 I2S overlay stays and needs the HAT block; give --without-i2s as well" >&2; exit 2
fi
PENDING=0 REBOOT=0
say() { printf '%s\n' "$*"; }
todo() { PENDING=1; if [ "$CHECK" = 1 ]; then say "WOULD: $*"; else say "DO:    $*"; fi; }
ok() { say "ok:    $*"; }

# --- 0. sanity: the right board -------------------------------------------------------------
if [ -z "$R" ]; then
    grep -q 'Raspberry Pi 4 Model B' /proc/device-tree/model 2>/dev/null || { echo "not a Raspberry Pi 4 Model B: refused" >&2; exit 2; }
fi
[ -f "$CMDLINE" ] || { echo "$CMDLINE not found: refused" >&2; exit 2; }

# --- 1. user klaus: exists, group video (vcgencmd: /dev/vcio_gencmd is root:video 0660) ------------
if [ -z "$R" ]; then
    if getent passwd klaus >/dev/null; then ok "user klaus exists"
    else
        todo "create user klaus (no password; the owner adds the ssh key)"
        [ "$CHECK" = 1 ] || adduser --disabled-password --gecos klaus klaus
    fi
    if id -nG klaus 2>/dev/null | tr ' ' '\n' | grep -qx video; then ok "klaus is in group video"
    else todo "add klaus to group video (vcgencmd get_throttled; takes effect at the next login of klaus)"
        [ "$CHECK" = 1 ] || usermod -aG video klaus; fi
    # groups for the HAT (spidev and gpiochip nodes are root:spi / root:gpio 0660): only with --with-hat, removed by --without-hat
    for g in spi gpio; do
        if [ "$HAT" = 1 ]; then
            getent group "$g" >/dev/null || { echo "group $g does not exist on this board: refused" >&2; exit 2; }
            if id -nG klaus 2>/dev/null | tr ' ' '\n' | grep -qx "$g"; then ok "klaus is in group $g"
            else todo "add klaus to group $g (HAT: /dev/spidev0.0, /dev/gpiochip0; next login of klaus)"; [ "$CHECK" = 1 ] || usermod -aG "$g" klaus; fi
        elif [ "$NOHAT" = 1 ] && id -nG klaus 2>/dev/null | tr ' ' '\n' | grep -qx "$g"; then
            todo "remove klaus from group $g (--without-hat)"; [ "$CHECK" = 1 ] || gpasswd -d klaus "$g"
        fi
    done
fi

# --- 2. files/ -> / ------------------------------------------------------------------------
mode_of() { case "$1" in /etc/sudoers.d/*) echo 440 ;; /usr/local/sbin/*|/usr/local/bin/*) echo 755 ;; *) echo 644 ;; esac; }
while IFS= read -r -d '' src; do
    rel=${src#"$HERE/files"}
    dst=$R$rel
    want=$(mode_of "$rel")
    if [ -e "$dst" ] && [ ! -r "$dst" ]; then say "?:     $dst cannot read (not root)"; continue; fi
    if [ -f "$dst" ] && cmp -s "$src" "$dst" && { [ -n "$R" ] || [ "$(stat -c '%a %U %G' "$dst")" = "$want root root" ]; }; then
        ok "$rel"; continue
    fi
    if [ -f "$dst" ]; then todo "install $rel (content or mode/owner differs; old copy kept as $rel.orig-0078)"
    else todo "install $rel (new)"; fi
    [ "$CHECK" = 1 ] && { [ -f "$dst" ] && diff -u "$dst" "$src" | sed 's/^/       /' || true; continue; }
    case "$rel" in /etc/sudoers.d/*) visudo -cqf "$src" || { echo "sudoers syntax error in $src: refused" >&2; exit 2; } ;; esac
    [ -f "$dst" ] && [ ! -e "$dst.orig-0078" ] && cp -p "$dst" "$dst.orig-0078"
    # a backup inside sudoers.d is ignored by sudo (a name with a dot is skipped)
    if [ -n "$R" ]; then install -D -m "$want" "$src" "$dst"; else install -D -o root -g root -m "$want" "$src" "$dst"; fi
done < <(find "$HERE/files" -type f -print0 | sort -z)

# --- 2b. systemd units in files/etc/systemd/system ---------------------------------------------
# NOT_ENABLED (task 0097 F.1): units that are only installed (step 2) and reloaded, never enabled or started (the modem starts by hand until the owner decides)
NOT_ENABLED=" modem.service "
if [ -z "$R" ]; then
    for unit in "$HERE"/files/etc/systemd/system/*.service; do
        [ -e "$unit" ] || continue
        u=$(basename "$unit")
        case "$NOT_ENABLED" in
            *" $u "*)
                # daemon-reload only when systemd has not read the installed file yet (idempotent); no enable, no start
                if [ "$(systemctl show -p NeedDaemonReload --value "$u" 2>/dev/null)" = yes ]; then
                    todo "systemctl daemon-reload (unit $u installed or changed; not enabled, not started)"
                    [ "$CHECK" = 1 ] || systemctl daemon-reload
                else ok "unit $u known to systemd (not enabled by design)"; fi ;;
            *)
                if systemctl is-enabled -q "$u" 2>/dev/null; then ok "unit $u enabled"
                else todo "enable unit $u (governor performance from boot on)"
                    [ "$CHECK" = 1 ] || { systemctl daemon-reload; systemctl enable "$u"; }; fi ;;
        esac
    done
fi

# --- 3. kernel arguments (ONE line in /boot/firmware/cmdline.txt) -----------------------------
nlines=$(grep -c '[^[:space:]]' "$CMDLINE" || true)
[ "$nlines" = 1 ] || { echo "$CMDLINE has $nlines non-empty lines (must be exactly one): refused, nothing changed" >&2; exit 2; }
current=$(tr '\n' ' ' < "$CMDLINE" | sed 's/^[[:space:]]*//; s/[[:space:]]*$//')
newargs=$current
# set -f: the tokens (for example ds=nocloud;i=...) are only split, never expanded
set -f
while read -r tok; do
    case "$tok" in ''|'#'*) continue ;; esac
    key=${tok%%=*}
    if printf ' %s ' "$newargs" | grep -qF -- " $tok "; then ok "kernel argument $tok"; continue; fi
    old=""
    if [ "$key" != "$tok" ]; then
        for w in $newargs; do [ "${w%%=*}" = "$key" ] && old="$old $w"; done
    fi
    if [ -n "$old" ]; then
        todo "replace kernel argument${old} by $tok in $CMDLINE (reboot)"
        out="" done_=0
        for w in $newargs; do
            if [ "${w%%=*}" = "$key" ]; then
                [ "$done_" = 0 ] && out="${out:+$out }$tok"; done_=1
            else out="${out:+$out }$w"; fi
        done
        newargs=$out
    else
        todo "add kernel argument $tok to $CMDLINE (reboot)"; newargs="${newargs:+$newargs }$tok"
    fi
    REBOOT=1
done < "$HERE/kernel-args.txt"
set +f
if [ "$CHECK" = 0 ] && [ "$newargs" != "$current" ]; then
    case "$newargs" in *root=*) ;; *) echo "the new command line lost root=: refused, nothing changed" >&2; exit 2 ;; esac
    [ -e "$CMDLINE.orig-0078" ] || cp -p "$CMDLINE" "$CMDLINE.orig-0078"
    t=$(mktemp "$CMDLINE.XXXXXX")
    printf '%s\n' "$newargs" > "$t"
    chmod --reference="$CMDLINE" "$t"
    mv "$t" "$CMDLINE"
fi
[ "$CHECK" = 1 ] && [ "$newargs" != "$current" ] && say "       new line: $newargs"

# --- 4. packages ------------------------------------------------------------------------------
if [ "$PKG" = 1 ] && [ -z "$R" ]; then
    missing=()
    while read -r name scope _; do
        case "$name" in ''|'#'*) continue ;; esac
        [ "$scope" = i2s ] && [ "$LOOP" = 0 ] && [ "$SLAVE" = 0 ] && continue
        [ "$scope" = hat ] && [ "$HAT" = 0 ] && continue
        if dpkg-query -W -f='${Status}' "$name" 2>/dev/null | grep -q 'install ok installed'; then ok "package $name"
        else todo "install package $name"; missing+=("$name"); fi
    done < "$HERE/packages.txt"
    if [ "$CHECK" = 0 ] && [ ${#missing[@]} -gt 0 ]; then
        apt-get update && apt-get install -y --no-install-recommends "${missing[@]}"
    fi
fi

# --- 5. governor now (the unit above makes it permanent from the next boot on) ----------------
if [ -z "$R" ]; then
    for p in /sys/devices/system/cpu/cpufreq/policy*; do
        [ -e "$p/scaling_governor" ] || continue
        if [ "$(cat "$p/scaling_governor")" = performance ]; then ok "$(basename "$p") governor performance"
        else todo "set $(basename "$p") governor to performance now"; [ "$CHECK" = 1 ] || echo performance > "$p/scaling_governor"; fi
    done
fi

# --- 6. I2S overlay (only with --with-i2s-loopback / --with-i2s-slave32 / --without-i2s; task 0079 item 3a) ------------------
# One marked block at the end of /boot/firmware/config.txt (after the last [all] section of the file, so no [cm4]/[pi5] filter
# applies); backup config.txt.orig-0079. The overlay is compiled on the board from the tree (dtc -@) into /boot/firmware/overlays/.
BEGIN_MARK="# image/raspi I2S begin (apply.sh, task 0079; do not edit by hand)"
END_MARK="# image/raspi I2S end"
block_now() { [ -f "$CONFIG" ] && awk -v b="$BEGIN_MARK" -v e="$END_MARK" '$0 == b {in_ = 1; next} $0 == e {in_ = 0; next} in_ && /^dtoverlay=/' "$CONFIG" || true; }
want_line=""
if [ "$LOOP" = 1 ]; then
    want_line="dtoverlay=i2s-loopback"; [ "$SLOTW" = 24 ] && want_line="dtoverlay=i2s-loopback,slot_width=24"
    OVL=i2s-loopback
elif [ "$SLAVE" = 1 ]; then
    want_line="dtoverlay=sx1255-i2s-slave32"; OVL=sx1255-i2s-slave32
fi
have_line=$(block_now)
if [ "$LOOP" = 0 ] && [ "$SLAVE" = 0 ] && [ "$NOI2S" = 0 ]; then
    say "info:  I2S block in config.txt: ${have_line:-none} (no I2S option given: left as it is)"
else
    if [ -n "$want_line" ]; then
        [ -f "$CONFIG" ] || { echo "$CONFIG not found: refused" >&2; exit 2; }
        dtbo=$R/boot/firmware/overlays/$OVL.dtbo
        tmpd=$(mktemp -d); trap 'rm -rf "$tmpd"' EXIT
        if command -v dtc >/dev/null; then
            dtc -q -@ -I dts -O dtb -o "$tmpd/$OVL.dtbo" "$HERE/i2s/$OVL.dts" || { echo "dtc failed on i2s/$OVL.dts: refused" >&2; exit 2; }
            if [ -f "$dtbo" ] && cmp -s "$tmpd/$OVL.dtbo" "$dtbo"; then ok "overlay $OVL.dtbo"
            else todo "install /boot/firmware/overlays/$OVL.dtbo (compiled from i2s/$OVL.dts)"; REBOOT=1
                [ "$CHECK" = 1 ] || install -D -m 644 "$tmpd/$OVL.dtbo" "$dtbo"; fi
        else
            todo "install package device-tree-compiler (dtc) first, then run again"
        fi
        if [ "$LOOP" = 1 ] && [ -z "$R" ]; then
            if id -nG klaus 2>/dev/null | tr ' ' '\n' | grep -qx audio; then ok "klaus is in group audio"
            else todo "add klaus to group audio (/dev/snd of the loopback card; next login of klaus)"; [ "$CHECK" = 1 ] || usermod -aG audio klaus; fi
        fi
    fi
    if [ "$have_line" = "$want_line" ]; then ok "I2S block in config.txt: ${want_line:-none}"
    else
        todo "I2S block in config.txt: '${have_line:-none}' -> '${want_line:-none}' (reboot)"; REBOOT=1
        if [ "$CHECK" = 0 ]; then
            [ -e "$CONFIG.orig-0079" ] || cp -p "$CONFIG" "$CONFIG.orig-0079"
            t=$(mktemp "$CONFIG.XXXXXX")
            awk -v b="$BEGIN_MARK" -v e="$END_MARK" '$0 == b {skip = 1; next} $0 == e {skip = 0; next} !skip' "$CONFIG" > "$t"
            # drop trailing empty lines left by an earlier block, then append the new block after an [all] line
            sed -i -e :a -e '/^\n*$/{$d;N;ba' -e '}' "$t"
            if [ -n "$want_line" ]; then printf '\n%s\n[all]\n%s\n%s\n' "$BEGIN_MARK" "$want_line" "$END_MARK" >> "$t"; fi
            chmod --reference="$CONFIG" "$t"
            mv "$t" "$CONFIG"
        fi
    fi
fi

# --- 7. HAT block (only with --with-hat / --without-hat; task 0084) --------------------------------------------
# SPI0 with one chip select (the HAT has CE0 only; the firmware already enables SPI0 with two chip selects, see README), RESET GPIO5 released as
# input without pull (the chip's RESET is active high, high-Z when idle), ALLOW_TX / ALLOW_RX (GPIO22 / 23) inputs with pull-down (the HAT has 1 Mohm
# pull-downs too): chip TX supply off from the first moment of the boot. The same file layout as the I2S block: a block after an [all] line.
if [ "$HAT" = 0 ] && [ "$NOHAT" = 0 ]; then
    say "info:  HAT block in config.txt: $([ -n "$hat_block_cfg" ] && echo set || echo none); HAT on the board: $([ "$hat_present" = 1 ] && echo yes || echo no) (no HAT option given: left as it is)"
else
    want_hat=""; [ "$HAT" = 1 ] && want_hat=$HAT_LINES
    if [ "$hat_block_cfg" = "$want_hat" ]; then ok "HAT block in config.txt: $([ -n "$want_hat" ] && echo set || echo none)"
    else
        [ -f "$CONFIG" ] || { echo "$CONFIG not found: refused" >&2; exit 2; }
        todo "HAT block in config.txt: '$(echo "$hat_block_cfg" | tr '\n' ' ')' -> '$(echo "$want_hat" | tr '\n' ' ')' (reboot)"; REBOOT=1
        if [ "$CHECK" = 0 ]; then
            [ -e "$CONFIG.orig-0084" ] || cp -p "$CONFIG" "$CONFIG.orig-0084"
            t=$(mktemp "$CONFIG.XXXXXX")
            awk -v b="$HAT_BEGIN" -v e="$HAT_END" '$0 == b {skip = 1; next} $0 == e {skip = 0; next} !skip' "$CONFIG" > "$t"
            sed -i -e :a -e '/^\n*$/{$d;N;ba' -e '}' "$t"
            if [ -n "$want_hat" ]; then printf '\n%s\n[all]\n%s\n%s\n' "$HAT_BEGIN" "$want_hat" "$HAT_END" >> "$t"; fi
            chmod --reference="$CONFIG" "$t"
            mv "$t" "$CONFIG"
        fi
    fi
fi

if [ "$CHECK" = 1 ]; then
    [ "$PENDING" = 1 ] && { say "--check: changes pending (nothing was changed)"; exit 1; }
    say "--check: board matches the tree"; exit 0
fi
[ "$REBOOT" = 1 ] && say "done. REBOOT needed (kernel arguments, I2S overlay or HAT block), then log in again (group video, limits) and run verify.sh" || say "done. Log in again (group video, limits), then run verify.sh."
exit 0
