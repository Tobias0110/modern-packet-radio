#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0084 group 4 / task 0087 item D (TX level, then loopback), the board side. CONDUCTED ONLY, the owner does all cabling (tools/raspi-board/hat0084/
# README.md, "Group 4"); frequency 430.000 MHz for the RX and the TX LO (owner 2026-12-05). PA control: option (b), JP1 open: GPIO23 (ALLOW_RX) held
# low, GPIO22 (ALLOW_TX) switches the chip's TX supply, ONLY through tools/hat_pa.py (never both asynchronous inputs released together).
# The PC driver bench/hat_group4.py calls the steps below; nothing here is started without the owner's go for the step.
#   bash group4.sh setup                         hat_pa safe, chip reset, init-rx-b2, RX and TX LO 430.000 MHz (RX PLL lock read; the TX PLL needs
#                                                MODE.tx_enable and is read in _burst), TXFE1 0x00 and MODE 0x03 (ref + rx: the chip clocks the I2S bus,
#                                                TX bits 0) read back
#   bash group4.sh supply --seconds S            4a: GPIO22 high for S seconds (hat_pa run --tx -- sleep S), the chip's TX bits stay 0 (read before / after)
#   bash group4.sh tx --dbfs X --seconds S       4b: a burst of S seconds (<= 10): tone at +10 kHz at X dBFS in the TX stream (g4_tone.py, i2s_play)
#   bash group4.sh tx --zeros --seconds S        4b: the same with all-zero frames
#   bash group4.sh loop --dbfs X --seconds S     4c cable loopback J2 -> pads -> J1: as tx, plus a capture (i2s_rec, a second process on core 3, FIFO 80;
#                                                i2s_duplex has no file input or output) 0.7 s into the burst for S - 1.5 s, analysed with g3_analyse.py
#   bash group4.sh rfloop --dbfs X --seconds S   4c the chip's own rf_loopback_en (CK_SEL bit 2) with GPIO22 LOW (hat_pa run without --tx): nothing may
#                                                appear on air; capture and tone metrics as in loop; the PC reads J2 meanwhile
#   bash group4.sh end                           MODE 0x01, TX bits and loopback bits read back 0, hat_pa safe, hat_pa status must say row 1
#   bash group4.sh _burst FILE S [--rec F] [--rfloop] [--swap-slots]    INTERNAL: runs only as the child of `hat_pa.py run [--tx]` (pinctrl evidence)
# Add --swap-slots to tx / loop / rfloop to exchange the TX slots (i2s_play --swap-slots) if the tone shows at -10 kHz.
# Every step prints the Placement line and ends with `finish` (summary JSON $WORK/hat0084_group4_<step>_summary.json). Marker lines for the PC driver:
# `#tx on <epoch>`, `#play started`, `#tx off`, `#temp_start / #temp_end <mC>`, `#tone ...`. The chip's TX bits are set ONLY inside _burst (the only
# place with --allow-tx); the top-level trap (EXIT, TERM, INT, HUP; ERR is not trapped: the script does not use set -e and a failing read is a FAIL item)
# writes the TX bits off and runs hat_pa safe on every way out, installed before the step dispatch.
# Environment: DEVICE, PLAY_DEVICE, RATE (150000), ALSA_RATE (192000 placeholder), I2S_BIN, PERIOD (128), OFFSET_HZ (10000), TEMP_STOP_MC (75000), FREQ_MHZ (430.0).
set -u
PLACE_CPU=2 PLACE_FIFO=80
HERE=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
WORK_=$(cd "$HERE/../../.." && pwd)
# _burst is the child of `hat_pa.py run` on the bookkeeping cores 0-1 (SCHED_OTHER), not the I/O thread: it pins i2s_play / i2s_rec itself (core 2 / 3,
# FIFO 80), so the placement check of board_placement.sh (which wants this script on core 2 FIFO 80 and exits 3 otherwise) does not apply to it
[ "${1:-}" = _burst ] && export PLACE_NOT_PRODUCT=1
. "$WORK_/cpp/tools/board_placement.sh"     # re-executes this script under taskset -c 2 chrt -f 80 (the I/O thread's core and class)
. "$HERE/lib.sh"
HAT_PA=$WORK/tools/hat_pa.py
STEP=${1:-}; shift || true
DBFS="" SECS="" ZEROS=0 SWAP=0
while [ $# -gt 0 ]; do case "$1" in
    --dbfs) shift; DBFS=${1:?} ;; --seconds) shift; SECS=${1:?} ;; --zeros) ZEROS=1 ;; --swap-slots) SWAP=1 ;;
    *) if [ "$STEP" = _burst ]; then break; fi; echo "unknown argument $1"; exit 2 ;; esac; shift; done
FREQ_MHZ=${FREQ_MHZ:-430.0}
RATE=${RATE:-150000} PERIOD=${PERIOD:-128} OFFSET_HZ=${OFFSET_HZ:-10000}
ALSA_RATE=${ALSA_RATE-192000}
I2S_BIN=${I2S_BIN:-$WORK/cpp-spike/build-a64/bin}
TEMP_STOP_MC=${TEMP_STOP_MC:-75000}
OUT=$WORK/hat0084; mkdir -p "$OUT"
MARKS=$OUT/g4_marks.log
AN="python3 $HERE/g3_analyse.py"
FINAL_MODE=keep
BG_PIDS=""
temp() { cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null || echo 0; }
pa() { taskset -c 0-1 chrt -o 0 python3 "$HAT_PA" "$@"; }       # the PA-control driver on the bookkeeping cores
an() { taskset -c 0-1 chrt -o 0 $AN "$@"; }
mark() { echo "$*"; echo "$*" >> "$MARKS"; }

# ---- the way out of every step: TX bits off first, then the PA-control lines (GPIO22 low first, inside hat_pa) -----------------------------------
chip_tx_off() {      # the TX bits of MODE cleared (MODE FINAL_MODE in `end`; otherwise the other bits kept), the loopback bits of CK_SEL cleared, read back
    if [ "$FINAL_MODE" = 0x01 ]; then ctl write MODE 0x01
    else ctl read MODE; local m0; m0=$(jf 'd["registers"][0]["value"]')
        if [ -n "$m0" ]; then [ $(( m0 & 0x0c )) != 0 ] && ctl write MODE $(( m0 & ~0x0c )); else ctl write MODE 0x01; fi
    fi
    ctl read CK_SEL; local ck; ck=$(jf 'd["registers"][0]["value"]')
    if [ -n "$ck" ] && [ $(( ck & 0x0c )) != 0 ]; then ctl write CK_SEL $(( ck & ~0x0c )); fi
    ctl read MODE; local m; m=$(jf 'd["registers"][0]["value"]')
    if [ -n "$m" ] && [ $(( m & 0x0c )) = 0 ]; then echo "#trap TX bits off (MODE $m)"; else echo "#trap WARNING: MODE '$m' after the TX-off write"; fi
}
on_exit() {
    local rc=$?
    trap - EXIT TERM INT HUP
    if [ -n "$BG_PIDS" ]; then kill $BG_PIDS 2>/dev/null; wait $BG_PIDS 2>/dev/null; fi
    chip_tx_off
    # _burst runs as the child of `hat_pa run`, which holds the lines and ends the hold (GPIO22 low first) after this process has exited
    if [ "$STEP" != _burst ]; then pa safe 2>&1 | tail -n 3; fi
    [ "$STEP" = _burst ] && mark "#tx off $(date +%s.%N)"
    rm -f "$ITEMS"
    exit $rc
}
trap on_exit EXIT                    # installed before any step runs (a test checks the order)
trap 'exit 143' TERM
trap 'exit 130' INT
trap 'exit 129' HUP

echo "#info date_start $(date -Is) step $STEP dbfs ${DBFS:-} seconds ${SECS:-} zeros $ZEROS swap $SWAP freq $FREQ_MHZ"
echo "#info governor $(cat /sys/devices/system/cpu/cpu2/cpufreq/scaling_governor)  temp_start_mC $(temp)  load $(cut -d' ' -f1-3 /proc/loadavg)"
place_vcgencmd_info start
echo "Placement: i2s_play (I/O thread) on core 2, SCHED_FIFO 80; i2s_rec (second process, loop / rfloop only) on core 3, SCHED_FIFO 80; this script re-executed by board_placement.sh on core 2 FIFO 80 (_burst: bookkeeping cores 0-1 SCHED_OTHER as the child of hat_pa, the I/O processes pinned explicitly); SPI tool, hat_pa and the analysis on cores 0-1 SCHED_OTHER; kernel arguments from the board: isolcpus=$(place_cmdline_arg isolcpus) irqaffinity=$(place_cmdline_arg irqaffinity); neighbours: none (idle board). Nothing here is a timing number; the level measurements do not depend on the placement."

device() {
    grep -q '\[sx1255' /proc/asound/cards 2>/dev/null || { item card FAIL "ALSA card sx1255 missing"; finish "group4_$STEP"; exit 1; }
    if [ -z "${DEVICE:-}" ]; then
        n=$(arecord -l 2>/dev/null | sed -n 's/^card \([0-9]*\): sx1255 .*, device \([0-9]*\):.*/\1 \2/p' | head -1)
        [ -n "$n" ] && DEVICE="hw:${n% *},${n#* }"
    fi
    [ -n "${DEVICE:-}" ] || { item device FAIL "no capture device of card sx1255"; finish "group4_$STEP"; exit 1; }
    if [ -z "${PLAY_DEVICE:-}" ]; then
        n=$(aplay -l 2>/dev/null | sed -n 's/^card \([0-9]*\): sx1255 .*, device \([0-9]*\):.*/\1 \2/p' | head -1)
        PLAY_DEVICE=${n:+hw:${n% *},${n#* }}; PLAY_DEVICE=${PLAY_DEVICE:-$DEVICE}
    fi
}
tx_off_check() {
    ctl read MODE; m=$(jf 'd["registers"][0]["value"]')
    [ -n "$m" ] && [ $(( m & 0x0c )) = 0 ] && item mode_tx_off PASS "MODE $m: tx_enable 0, driver_enable 0" || item mode_tx_off FAIL "MODE '$m'"
    ctl read CK_SEL; ck=$(jf 'd["registers"][0]["value"]')
    [ -n "$ck" ] && [ $(( ck & 0x0c )) = 0 ] && item loopback_off PASS "CK_SEL $ck: no loopback bit" || item loopback_off FAIL "CK_SEL '$ck'"
    ctl read TXFE1; [ "$(jf 'd["registers"][0]["value"] & 0x7f')" = 0 ] && item txfe1_zero PASS "TXFE1 bits 6-0 = 0 (lowest TX gain)" || item txfe1_zero FAIL "TXFE1 not 0"
}
pa_row1() {       # hat_pa status must say row 1 (both lines low, TX supply off); the lines must not be held by another process
    local o; o=$(pa status 2>&1); local rc=$?
    echo "#pa_status $o"
    if [ $rc = 0 ] && printf '%s' "$o" | grep -q '"row": 1'; then item pa_row1 PASS "GPIO22 low, GPIO23 low (row 1): $o"; return 0; fi
    item pa_row1 FAIL "rc $rc: $o"; return 1
}
need_secs() {       # need_secs MAX: --seconds a number in (0, MAX]
    [ -n "$SECS" ] && awk -v s="$SECS" -v m="$1" 'BEGIN{exit !(s > 0 && s <= m)}' || { echo "--seconds S with 0 < S <= $1 needed (got '${SECS:-}')"; exit 2; }
}
need_level() {
    [ "$ZEROS" = 1 ] && return 0
    [ -n "$DBFS" ] && awk -v s="$DBFS" 'BEGIN{exit !(s <= 0 && s >= -100)}' || { echo "--dbfs X with -100 <= X <= 0 (or --zeros) needed (got '${DBFS:-}')"; exit 2; }
}
rec3() {      # rec3 FILE SECONDS: a capture on core 3, FIFO 80 (a second I2S stream of the same card)
    local args=(--device "$DEVICE" --rate "$RATE" --seconds "$2" --period "$PERIOD" --slave --quiet --out "$1")
    [ -n "${ALSA_RATE:-}" ] && args+=(--alsa-rate "$ALSA_RATE")
    taskset -c 3 chrt -f 80 "$I2S_BIN/i2s_rec" "${args[@]}" 2>/dev/null
}

# ---- the only place where the chip's TX bits are switched on ------------------------------------------------------------------------------------
burst_evidence() {      # $1 = 1 for rfloop (GPIO22 must be LOW): the pins as `pinctrl get` shows them, and the parent must be hat_pa.py run
    local pins; pins=$(pinctrl get 22,23 2>&1)
    # pinctrl's format for a line a gpiod request drives (read on the board 2026-12-07): "22: op -- pd | lo // GPIO22 = output"; the level is after "|"
    local want22=hi; [ "$1" = 1 ] && want22=lo
    echo "#evidence $(printf '%s' "$pins" | tr '\n' ' ')"
    printf '%s\n' "$pins" | grep -Eq "^ *22: +op .*\| +$want22( |$)" && printf '%s\n' "$pins" | grep -Eq "^ *23: +op .*\| +lo( |$)" \
        || { echo "REFUSED: pinctrl does not show GPIO22 as output $( [ "$1" = 1 ] && echo low || echo high ) and GPIO23 as output low"; return 1; }
    local parent; parent=$(ps -o args= -p "$PPID" 2>/dev/null)
    case "$parent" in *hat_pa.py*run*) ;; *) echo "REFUSED: the parent process is '$parent', not hat_pa.py run"; return 1 ;; esac
    return 0
}
burst() {      # _burst FILE SECONDS [--rec FILE] [--rfloop] [--swap-slots]
    trap on_exit EXIT; trap 'exit 143' TERM; trap 'exit 130' INT; trap 'exit 129' HUP
    local file=${1:?} secs=${2:?} recf="" rfloop=0 swap=(); shift 2
    while [ $# -gt 0 ]; do case "$1" in
        --rec) shift; recf=${1:?} ;; --rfloop) rfloop=1 ;; --swap-slots) swap=(--swap-slots) ;;
        *) echo "_burst: unknown argument $1"; exit 2 ;; esac; shift; done
    awk -v s="$secs" 'BEGIN{exit !(s > 0 && s <= 10)}' || { echo "REFUSED: a burst is at most 10 s (got $secs)"; exit 2; }
    burst_evidence "$rfloop" || exit 2
    # the devices come from the parent step (run_burst exports them): checked BEFORE any TX bit, so a missing name can never end a burst after TX is on
    [ -n "${PLAY_DEVICE:-}" ] && [ -n "${DEVICE:-}" ] || { echo "REFUSED: PLAY_DEVICE / DEVICE not set (run_burst exports them)"; exit 2; }
    local t0; t0=$(temp); mark "#temp_start $t0"
    [ "$t0" -ge "$TEMP_STOP_MC" ] 2>/dev/null && { echo "REFUSED: Pi at $t0 mC, limit $TEMP_STOP_MC"; exit 2; }
    ctl --allow-tx write TXFE1 0x00
    ctl read TXFE1; [ "$(jf 'd["registers"][0]["value"] & 0x7f')" = 0 ] || { echo "ABORT: TXFE1 not 0"; exit 1; }
    if [ "$rfloop" = 1 ]; then
        ctl --allow-tx set CK_SEL.rf_loopback_en 1
        ctl read CK_SEL; [ $(( $(jf 'd["registers"][0]["value"]') & 0x04 )) != 0 ] || { echo "ABORT: rf_loopback_en not set"; exit 1; }
    fi
    ctl --allow-tx write MODE 0x0F
    ctl read MODE; [ "$(jf 'd["registers"][0]["value"]')" = 15 ] || { echo "ABORT: MODE not 0x0F after the write"; exit 1; }
    sleep 0.2
    ctl status; local lt lr; lt=$(jf 'd["status"]["pll_lock_tx"]'); lr=$(jf 'd["status"]["pll_lock_rx"]')
    mark "#pll tx $lt rx $lr"
    [ "$lt" = 1 ] && [ "$lr" = 1 ] || { echo "ABORT: PLL not locked (tx $lt rx $lr)"; exit 1; }
    mark "#tx on $(date +%s.%N)"
    local pargs=(--transmit --device "$PLAY_DEVICE" --period "$PERIOD" "${swap[@]}")
    [ -n "${ALSA_RATE:-}" ] && pargs+=(--alsa-rate "$ALSA_RATE")
    taskset -c 2 chrt -f 80 "$I2S_BIN/i2s_play" "${pargs[@]}" "$file" & BG_PIDS="$!"
    local pp=$!
    sleep 0.5; mark "#play started"
    if [ -n "$recf" ]; then
        ( sleep 0.2; rec3 "$recf" "$(awk -v s="$secs" 'BEGIN{printf "%.2f", s - 1.5}')" ) & BG_PIDS="$BG_PIDS $!"
    fi
    wait $pp; local prc=$?
    wait ${BG_PIDS#* } 2>/dev/null
    mark "#play done rc $prc"
    BG_PIDS=""
    chip_tx_off
    local t1 th; t1=$(temp); th=$(vcgencmd get_throttled 2>/dev/null | sed 's/.*=//')
    mark "#temp_end $t1 throttled ${th:-?}"
    exit $prc
}

# ---- the steps ------------------------------------------------------------------------------------------------------------------------------------
run_burst() {   # run_burst FILE [extra _burst args]: hat_pa run (--tx unless rfloop) around _burst; result in $BRC; markers in $MARKS
    local f=$1; shift
    local tx=(--tx); [ "$STEP" = rfloop ] && tx=()
    : > "$MARKS"
    export DEVICE PLAY_DEVICE
    pa --log "$OUT/pa.log" run "${tx[@]}" -- bash "$HERE/group4.sh" _burst "$f" "$SECS" "$@"; BRC=$?
    echo "#hat_pa_rc $BRC"
}
burst_items() {   # judge the burst from the markers
    grep -q '^#tx on' "$MARKS" && grep -q '^#play done rc 0' "$MARKS" && [ "$BRC" = 0 ] && item burst PASS "tx on, stream played (exit 0), TX bits off again" \
        || item burst FAIL "hat_pa rc $BRC; markers: $(tr '\n' ' ' < "$MARKS" | cut -c1-300)"
    t1=$(sed -n 's/^#temp_end \([0-9]*\).*/\1/p' "$MARKS" | tail -1); th=$(sed -n 's/^#temp_end [0-9]* throttled \(.*\)/\1/p' "$MARKS" | tail -1)
    if [ -n "$t1" ] && [ "$t1" -lt "$TEMP_STOP_MC" ] && [ "${th:-0x0}" = 0x0 ]; then item thermal PASS "Pi $(sed -n 's/^#temp_start \([0-9]*\)/\1/p' "$MARKS" | head -1) -> $t1 mC, throttled $th"
    else item thermal FAIL "Pi end temperature '${t1:-}' mC (limit $TEMP_STOP_MC), throttled '${th:-}'"; fi
}
pre_state() {
    ctl read MODE; m=$(jf 'd["registers"][0]["value"]')
    [ "$m" = 3 ] && item pre_mode PASS "MODE 0x03 before the burst" || item pre_mode FAIL "MODE '$m' (run setup first)"
    [ "$m" = 3 ] || { finish "group4_$STEP"; exit 1; }
    pa_row1 || { finish "group4_$STEP"; exit 1; }
    ctl read STAT; item pre_stat INFO "$(jf 'd["registers"][0]["fields"]')"
}

case "$STEP" in
setup)
    pa safe; prc=$?
    [ $prc = 0 ] && item pa_safe PASS "hat_pa safe (GPIO23 low read back, GPIO22 low read back, released in order)" || { item pa_safe FAIL "hat_pa safe rc $prc"; finish group4_setup; exit 1; }
    device
    item devices INFO "capture $DEVICE, playback $PLAY_DEVICE ($(aplay -l 2>/dev/null | grep -c sx1255) playback entries of card sx1255)"
    ctl reset
    ctl init-rx-b2; [ "$CTL_RC" = 0 ] && item init PASS "init-rx-b2 (TX off)" || { item init FAIL "rc $CTL_RC"; finish group4_setup; exit 1; }
    ctl freq --rx "$FREQ_MHZ" --tx "$FREQ_MHZ"; [ "$CTL_RC" = 0 ] && item freq PASS "RX and TX LO $FREQ_MHZ MHz (FRF words $(jf 'd["freq"]["tx"]["regs"]'), actual $(jf 'd["freq"]["tx"]["actual_hz"]') Hz)" \
        || { item freq FAIL "rc $CTL_RC"; finish group4_setup; exit 1; }
    ctl write TXFE1 0x00
    ctl write MODE 0x03
    sleep 0.5
    ctl status; lr=$(jf 'd["status"]["pll_lock_rx"]'); lt=$(jf 'd["status"]["pll_lock_tx"]')
    [ "$lr" = 1 ] && item pll_rx PASS "RX PLL locked at $FREQ_MHZ MHz" || item pll_rx FAIL "RX PLL lock '$lr'"
    item pll_tx INFO "TX PLL lock now $lt (MODE.tx_enable is 0: the TX synthesiser runs only in a burst; _burst reads it after tx_enable and aborts without lock)"
    ctl read RXFE1; item rx_gains INFO "RXFE1: $(jf 'd["registers"][0]["fields"]')"
    tx_off_check
    ctl read MODE; [ "$(jf 'd["registers"][0]["value"]')" = 3 ] && item mode_03 PASS "MODE 0x03 (ref + rx) read back" || item mode_03 FAIL "MODE not 0x03"
    pa_row1
    place_vcgencmd_info end
    finish group4_setup ;;
supply)
    need_secs 120
    device
    pre_state
    tx_off_check
    : > "$MARKS"; mark "#temp_start $(temp)"
    [ "$(temp)" -lt "$TEMP_STOP_MC" ] || { item thermal FAIL "Pi at $(temp) mC before the supply"; finish group4_supply; exit 1; }
    pa --log "$OUT/pa.log" run --tx -- sleep "$SECS"; BRC=$?
    mark "#temp_end $(temp) throttled $(vcgencmd get_throttled 2>/dev/null | sed 's/.*=//')"
    echo "#hat_pa_rc $BRC"
    [ "$BRC" = 0 ] && item supply PASS "GPIO22 high for $SECS s with the chip's TX bits 0, then low" || item supply FAIL "hat_pa rc $BRC"
    tx_off_check
    pa_row1
    te=$(sed -n 's/^#temp_end \([0-9]*\).*/\1/p' "$MARKS" | tail -1)
    [ -n "$te" ] && [ "$te" -lt "$TEMP_STOP_MC" ] && item thermal PASS "Pi $te mC at the end" || item thermal FAIL "Pi end temperature '${te:-}' mC"
    place_vcgencmd_info end
    finish group4_supply ;;
tx|loop|rfloop)
    need_secs 10; need_level
    [ "$STEP" = loop ] && [ "$ZEROS" = 1 ] && { echo "loop needs --dbfs"; exit 2; }
    device
    pre_state
    tx_off_check
    f=$OUT/g4_stream.i2s; rm -f "$f" "$OUT/g4_cap.i2s"
    if [ "$ZEROS" = 1 ]; then taskset -c 0-1 chrt -o 0 python3 "$HERE/g4_tone.py" --zeros --seconds "$SECS" --out "$f" || { item stream FAIL "g4_tone.py"; finish "group4_$STEP"; exit 1; }
    else taskset -c 0-1 chrt -o 0 python3 "$HERE/g4_tone.py" --dbfs "$DBFS" --seconds "$SECS" --out "$f" || { item stream FAIL "g4_tone.py"; finish "group4_$STEP"; exit 1; }; fi
    extra=(); [ "$SWAP" = 1 ] && extra+=(--swap-slots)
    case "$STEP" in
        loop) extra+=(--rec "$OUT/g4_cap.i2s") ;;
        rfloop) extra+=(--rec "$OUT/g4_cap.i2s" --rfloop) ;;
    esac
    run_burst "$f" "${extra[@]}"
    burst_items
    if [ "$STEP" != tx ]; then
        if [ -s "$OUT/g4_cap.i2s" ]; then
            m=$(an tone "$OUT/g4_cap.i2s" --offset-hz "$OFFSET_HZ")
            echo "#tone $STEP ${DBFS:-zeros} $m"
            item tone INFO "$m"
        else item capture FAIL "no capture file"; fi
        rm -f "$OUT/g4_cap.i2s"
    fi
    rm -f "$f"
    tx_off_check
    pa_row1
    place_vcgencmd_info end
    finish "group4_$STEP" ;;
end)
    FINAL_MODE=0x01
    # a burst still running (the PC driver stopped on a limit and closed its ssh): ask hat_pa to end it (SIGTERM: GPIO22 low first), bounded wait
    if pgrep -f 'hat_pa.py .*run' > /dev/null 2>&1; then
        pkill -TERM -f 'hat_pa.py .*run' 2>/dev/null
        for _ in $(seq 1 30); do pgrep -f 'hat_pa.py .*run' > /dev/null 2>&1 || break; sleep 0.5; done
        pgrep -f 'hat_pa.py .*run' > /dev/null 2>&1 && item pa_run_gone FAIL "hat_pa run still alive after 15 s" || item pa_run_gone PASS "a running hat_pa run was ended with SIGTERM"
    fi
    chip_tx_off
    tx_off_check
    pa safe; prc=$?
    [ $prc = 0 ] && item pa_safe PASS "hat_pa safe" || item pa_safe FAIL "hat_pa safe rc $prc"
    pa_row1
    finish group4_end ;;
_burst) burst "$@" ;;
*) echo "usage: group4.sh setup | supply --seconds S | tx --dbfs X|--zeros --seconds S | loop --dbfs X --seconds S | rfloop --dbfs X --seconds S | end   [--swap-slots]"; exit 2 ;;
esac
