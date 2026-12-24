#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# shellcheck disable=SC2015  # pass/fail/say always return 0, so A && B || C is safe here
# Apply the image/nanopi tree to a running Armbian board (task 0062 item 1). Run by the OWNER as root.
# Idempotent: a second run changes nothing. Rules and change table: README.md next to this file.
#
#   sudo ./apply.sh --check        print what would change, change nothing (also runs without root;
#                                  root-only files are then reported as "cannot read")
#   sudo ./apply.sh                apply: files/, kernel-args.txt, packages.txt, governor now
#   sudo ./apply.sh --with-i2s     additionally compile and load the I2S0 overlay (only when the SX1255 is wired)
#   sudo ./apply.sh --with-i2s-loopback   instead: the H3-master LOOPBACK overlay (J2-19 wired to J2-21, no SX1255)
#                                  and /usr/local/sbin/i2s0-loop.sh; exclusive with --with-i2s (refused together)
#                                  (both I2S options also install /usr/local/sbin/i2s0-regs.sh, read-only register dump,
#                                  and /usr/local/sbin/i2s0-rebind.sh, driver unbind / bind for E6)
#   sudo ./apply.sh --with-i2s-slave32   instead: the SX1255 slave overlay with 32-bit slots at 150 kS/s (HAT, 38.4 MHz TCXO;
#                                  chip = clock master). NEVER without the HAT connected and configured: with no clock provider the
#                                  H3 waits for a clock that is not there. Exclusive with the other two I2S options (refused together)
#   --no-packages                  skip the package step (offline board)
#
# Exit code: 0 = nothing to change (or applied), 1 = --check found changes, 2 = usage or refused.
set -euo pipefail
HERE=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
CHECK=0 I2S=0 LOOP=0 SLAVE=0 PKG=1
for a in "$@"; do
    case "$a" in
        --check) CHECK=1 ;;
        --with-i2s) I2S=1 ;;
        --with-i2s-loopback) LOOP=1 ;;
        --with-i2s-slave32) SLAVE=1 ;;
        --no-packages) PKG=0 ;;
        -h|--help) sed -n '2,19p' "$0"; exit 0 ;;
        *) echo "unknown argument: $a" >&2; exit 2 ;;
    esac
done
if [ $((I2S + LOOP + SLAVE)) -gt 1 ]; then
    echo "--with-i2s, --with-i2s-loopback and --with-i2s-slave32 are exclusive (one I2S overlay at a time): refused" >&2; exit 2
fi
# --with-i2s-slave32 uses all the I2S0 helper steps below (register dump, rebind): treat it as an I2S option
[ "$SLAVE" = 1 ] && I2S=1
if [ "$CHECK" = 0 ] && [ "$(id -u)" != 0 ]; then
    echo "apply.sh changes the OS and must run as root (use --check to look without root)" >&2; exit 2
fi
ENV=${ARMBIAN_ENV:-/boot/armbianEnv.txt}
PENDING=0 REBOOT=0
say() { printf '%s\n' "$*"; }
todo() { PENDING=1; if [ "$CHECK" = 1 ]; then say "WOULD: $*"; else say "DO:    $*"; fi; }
ok() { say "ok:    $*"; }

# --- 0. sanity: the right board -------------------------------------------------------------
grep -q '^BOARD=nanopineo$' /etc/armbian-release 2>/dev/null || { echo "not a nanopineo Armbian image: refused" >&2; exit 2; }

# --- 1. user klaus (test user; owner 2026-11-06) ----------------------------------------------
if getent passwd klaus >/dev/null; then ok "user klaus exists"
else
    todo "create user klaus (no password; the owner adds the ssh key)"
    [ "$CHECK" = 1 ] || adduser --disabled-password --gecos klaus klaus
fi

# --- 2. files/ -> / ------------------------------------------------------------------------
mode_of() { case "$1" in /etc/sudoers.d/*) echo 440 ;; /usr/local/sbin/*) echo 755 ;; *) echo 644 ;; esac; }
while IFS= read -r -d '' src; do
    dst=${src#"$HERE/files"}
    want=$(mode_of "$dst")
    if [ -e "$dst" ] && [ ! -r "$dst" ]; then say "?:     $dst cannot read (not root)"; continue; fi
    if [ -f "$dst" ] && cmp -s "$src" "$dst" && [ "$(stat -c '%a %U %G' "$dst")" = "$want root root" ]; then
        ok "$dst"; continue
    fi
    if [ -f "$dst" ]; then todo "install $dst (content or mode/owner differs; old copy kept as $dst.orig-0062)"
    else todo "install $dst (new)"; fi
    [ "$CHECK" = 1 ] && { [ -f "$dst" ] && diff -u "$dst" "$src" | sed 's/^/       /' || true; continue; }
    case "$dst" in /etc/sudoers.d/*) visudo -cqf "$src" || { echo "sudoers syntax error in $src: refused" >&2; exit 2; } ;; esac
    [ -f "$dst" ] && [ ! -e "$dst.orig-0062" ] && cp -p "$dst" "$dst.orig-0062"
    # a backup inside sudoers.d would be read by sudo only if it had no dot; .orig-0062 has one, so it is ignored
    install -D -o root -g root -m "$want" "$src" "$dst"
    case "$dst" in /etc/default/cpufrequtils) REBOOT=1 ;; esac
done < <(find "$HERE/files" -type f -print0 | sort -z)

# --- 2b. systemd units in files/etc/systemd/system: enabled (they start at the next boot) ----------
# A unit whose file contains the line "# apply.sh: install only" is installed but never enabled or disabled here:
# the owner switches it on for a measurement (task 0065: i2s-dma-irq.service).
for unit in "$HERE"/files/etc/systemd/system/*.service; do
    [ -e "$unit" ] || continue
    u=$(basename "$unit")
    if grep -q '^# apply.sh: install only' "$unit"; then
        ok "unit $u installed, not enabled by apply.sh (now: $(systemctl is-enabled "$u" 2>/dev/null || true); the owner switches it)"
        continue
    fi
    if systemctl is-enabled -q "$u" 2>/dev/null; then ok "unit $u enabled"
    else todo "enable unit $u (starts at the next boot)"; REBOOT=1
        [ "$CHECK" = 1 ] || { systemctl daemon-reload; systemctl enable "$u"; }; fi
done

# --- 2c. obsolete files of earlier versions of this tree (obsolete.txt): units disabled, files removed ---------
while read -r dst; do
    case "$dst" in ''|'#'*) continue ;; esac
    if [ ! -e "$dst" ]; then ok "obsolete $dst absent"; continue; fi
    todo "remove obsolete $dst"
    [ "$CHECK" = 1 ] && continue
    case "$dst" in *.service) systemctl disable --now "$(basename "$dst")" 2>/dev/null || true ;; esac
    rm -f "$dst"
    case "$dst" in *.service) systemctl daemon-reload ;; esac
done < "$HERE/obsolete.txt"

# --- 3. kernel arguments (extraargs= in armbianEnv.txt) -------------------------------------
current=$(sed -n 's/^extraargs=//p' "$ENV" | tail -n 1)
newargs=$current
# A token KEY=VALUE replaces an existing token with the same KEY (isolcpus=3 -> isolcpus=2-3), it is never added twice.
while read -r tok; do
    case "$tok" in ''|'#'*) continue ;; esac
    key=${tok%%=*}
    if printf ' %s ' "$newargs" | grep -qF " $tok "; then ok "kernel argument $tok"; continue; fi
    old=""
    if [ "$key" != "$tok" ]; then
        for w in $newargs; do [ "${w%%=*}" = "$key" ] && old="$old $w"; done
    fi
    if [ -n "$old" ]; then
        todo "replace kernel argument${old} by $tok in extraargs in $ENV (reboot)"
        out="" done_=0
        for w in $newargs; do
            if [ "${w%%=*}" = "$key" ]; then
                [ "$done_" = 0 ] && out="${out:+$out }$tok"; done_=1
            else out="${out:+$out }$w"; fi
        done
        newargs=$out
    else
        todo "add kernel argument $tok to extraargs in $ENV (reboot)"; newargs="${newargs:+$newargs }$tok"
    fi
    REBOOT=1
done < "$HERE/kernel-args.txt"

# --- 4. I2S overlay (only --with-i2s or --with-i2s-loopback; the two are exclusive and replace each other) ---
newuov=""
if [ "$I2S" = 1 ] || [ "$LOOP" = 1 ]; then
    if [ "$LOOP" = 1 ]; then ovl=sx1255-i2s0-loopback; elif [ "$SLAVE" = 1 ]; then ovl=sx1255-i2s0-slave32; else ovl=sx1255-i2s0; fi
    others=""; for o in sx1255-i2s0 sx1255-i2s0-loopback sx1255-i2s0-slave32; do [ "$o" = "$ovl" ] || others="$others $o"; done
    dtbo=/boot/overlay-user/$ovl.dtbo
    tmp=$(mktemp); trap 'rm -f "$tmp"' EXIT
    dtc -q -@ -I dts -O dtb -o "$tmp" "$HERE/i2s/$ovl.dts"
    if [ -f "$dtbo" ] && cmp -s "$tmp" "$dtbo"; then ok "$dtbo"
    else todo "install $dtbo (reboot)"; REBOOT=1
        [ "$CHECK" = 1 ] || install -D -o root -g root -m 644 "$tmp" "$dtbo"; fi
    uov=$(sed -n 's/^user_overlays=//p' "$ENV" | tail -n 1)
    want=""; has=0
    for w in $uov; do
        case " $others " in *" $w "*) continue ;; esac
        if [ "$w" = "$ovl" ]; then has=1; fi
        want="${want:+$want }$w"
    done
    for other in $others; do
        if printf ' %s ' "$uov" | grep -qF " $other "; then
            todo "remove $other from user_overlays in $ENV (exclusive with $ovl; reboot)"; REBOOT=1; has=0
        fi
    done
    if [ "$has" = 1 ] && [ "$want" = "$uov" ]; then ok "user_overlays has $ovl"
    else
        [ "$has" = 1 ] || { todo "add $ovl to user_overlays in $ENV (reboot)"; want="${want:+$want }$ovl"; REBOOT=1; }
        newuov=$want
    fi
    if grep -q '^overlays=.*\bi2c1\b' "$ENV"; then echo "WARNING: i2c1 overlay is enabled and shares PA18/PA19 with I2S0" >&2; fi
fi
if [ "$I2S" = 1 ] || [ "$LOOP" = 1 ]; then
    for h in "i2s0-regs.sh:read-only I2S0 register dump, root only" "i2s0-rebind.sh:I2S0 driver unbind / bind (E6), root only"; do
        src=$HERE/i2s/${h%%:*} dst=/usr/local/sbin/${h%%:*}
        if [ -f "$dst" ] && cmp -s "$src" "$dst" && [ "$(stat -c '%a %U %G' "$dst")" = "755 root root" ]; then ok "$dst"
        else todo "install $dst (mode 755; ${h#*:})"
            [ "$CHECK" = 1 ] || install -D -o root -g root -m 755 "$src" "$dst"; fi
    done
fi
if [ "$LOOP" = 1 ]; then
    src=$HERE/i2s/i2s0-loop.sh dst=/usr/local/sbin/i2s0-loop.sh
    if [ -f "$dst" ] && cmp -s "$src" "$dst" && [ "$(stat -c '%a %U %G' "$dst")" = "755 root root" ]; then ok "$dst"
    else todo "install $dst (mode 755; internal LOOP bit helper, root only)"
        [ "$CHECK" = 1 ] || install -D -o root -g root -m 755 "$src" "$dst"; fi
fi

# write armbianEnv.txt once (backup first)
if [ "$CHECK" = 0 ] && { [ "$newargs" != "$current" ] || [ -n "$newuov" ]; }; then
    [ -e "$ENV.orig-0062" ] || cp -p "$ENV" "$ENV.orig-0062"
    t=$(mktemp)
    awk -v ea="$newargs" -v uo="$newuov" '
        /^extraargs=/ { if (!e) print "extraargs=" ea; e=1; next }
        /^user_overlays=/ && uo != "" { if (!u) print "user_overlays=" uo; u=1; next }
        { print }
        END { if (!e && ea != "") print "extraargs=" ea; if (!u && uo != "") print "user_overlays=" uo }' "$ENV" > "$t"
    install -o root -g root -m 644 "$t" "$ENV"; rm -f "$t"
fi

# --- 5. packages ------------------------------------------------------------------------------
if [ "$PKG" = 1 ]; then
    missing=()
    while read -r name scope _; do
        case "$name" in ''|'#'*) continue ;; esac
        [ "$scope" = i2s ] && [ "$I2S" = 0 ] && [ "$LOOP" = 0 ] && continue
        if dpkg-query -W -f='${Status}' "$name" 2>/dev/null | grep -q 'install ok installed'; then ok "package $name"
        else todo "install package $name"; missing+=("$name"); fi
    done < "$HERE/packages.txt"
    if [ "$CHECK" = 0 ] && [ ${#missing[@]} -gt 0 ]; then
        apt-get update && apt-get install -y --no-install-recommends "${missing[@]}"
    fi
fi

# --- 6. governor now (the file above makes it permanent from the next boot on) ----------------
gov=$(sed -n 's/^GOVERNOR=//p' "$HERE/files/etc/default/cpufrequtils")
for p in /sys/devices/system/cpu/cpufreq/policy*; do
    [ -e "$p/scaling_governor" ] || continue
    if [ "$(cat "$p/scaling_governor")" = "$gov" ]; then ok "$(basename "$p") governor $gov"
    else todo "set $(basename "$p") governor to $gov now"; [ "$CHECK" = 1 ] || echo "$gov" > "$p/scaling_governor"; fi
done

if [ "$CHECK" = 1 ]; then
    [ "$PENDING" = 1 ] && { say "--check: changes pending (nothing was changed)"; exit 1; }
    say "--check: board matches the tree"; exit 0
fi
[ "$REBOOT" = 1 ] && say "done. REBOOT needed (kernel arguments, overlay or boot-time governor), then run verify.sh" || say "done."
exit 0
