#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0084 group 3 (slot phase and I/Q, X1 passband; bench plan steps 3 and 4), the board side. Cabling (owner): the Lime TX at its minimum gain
# through attenuators to J1, level at J1 <= -30 dBm (read with the FSU at the attenuator output before J1 is connected); J2 unconnected; JP1 open.
# The chip's TX stays off (no --allow-tx anywhere). The Lime's CW tone is set by the PC driver bench/hat_group3.py, which calls the steps below.
#   bash group3.sh setup                        reset, init-rx-b2 (B2, 150 kS/s, 32-bit slots, LNA / PGA gains as init leaves them), gains read back
#   bash group3.sh tone --freq MHZ --label L    RX LO to MHZ, both PLL locks, 1 s capture, the tone metrics (g3_analyse.py) appended to g3_tone.jsonl
#   bash group3.sh starts --mode M --n N        N captures of 0.25 s, each a new i2s_rec process (a new ALSA stream start); per start the phase from
#                                               the tone sign. M: plain (the chip runs on), warmup (one start and stop of 128 frames before each
#                                               start, as W2 of task 0066), reinit (chip reset + init-rx-b2 + freq before each start), toggle (0.6 s
#                                               captures, MODE rx_enable cleared and set again after 0.3 s: the chip-side enable toggle; the phase before
#                                               and after the toggle). Started detached with raspi-run (500 starts take a few minutes).
#   bash group3.sh end                          MODE 0x01 (chip clocks off, TX off), TX bits read back 0
# Every step prints the Placement line and ends with `finish` (summary JSON $WORK/hat0084_group3_<step>_summary.json).
# Environment: DEVICE, RATE (150000), ALSA_RATE (192000, the placeholder; set empty to open ALSA at RATE), I2S_BIN, PERIOD (128), OFFSET_HZ (10000: the Lime's tone above the LO), TEMP_STOP_MC (75000).
set -u
PLACE_CPU=2 PLACE_FIFO=80
HERE=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
WORK_=$(cd "$HERE/../../.." && pwd)
. "$WORK_/cpp/tools/board_placement.sh"     # re-executes this script under taskset -c 2 chrt -f 80 (the I/O thread's core and class)
. "$HERE/lib.sh"
STEP=${1:-}; shift || true
FREQ="" LABEL="" MODE_="plain" N=500
while [ $# -gt 0 ]; do case "$1" in
    --freq) shift; FREQ=${1:?} ;; --label) shift; LABEL=${1:?} ;; --mode) shift; MODE_=${1:?} ;; --n) shift; N=${1:?} ;;
    *) echo "unknown argument $1"; exit 2 ;; esac; shift; done
RATE=${RATE:-150000} PERIOD=${PERIOD:-128} OFFSET_HZ=${OFFSET_HZ:-10000}
ALSA_RATE=${ALSA_RATE-192000}   # the placeholder rate of the slave32 overlay (group 2: the stub codec offers only standard rates); the real rate is the chip's
I2S_BIN=${I2S_BIN:-$WORK/cpp-spike/build-a64/bin}
OUT=$WORK/hat0084; mkdir -p "$OUT"
AN="python3 $HERE/g3_analyse.py"
temp() { cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null || echo na; }
echo "#info date_start $(date -Is) step $STEP freq ${FREQ:-} label ${LABEL:-} mode $MODE_ n $N"
echo "#info governor $(cat /sys/devices/system/cpu/cpu2/cpufreq/scaling_governor)  temp_start_mC $(temp)  load $(cut -d' ' -f1-3 /proc/loadavg)"
place_vcgencmd_info start
echo "Placement: i2s_rec (I/O thread) on core 2, SCHED_FIFO 80 (this script re-executed by board_placement.sh); SPI tool and analysis on cores 0-1 SCHED_OTHER; kernel arguments from the board: isolcpus=$(place_cmdline_arg isolcpus) irqaffinity=$(place_cmdline_arg irqaffinity); neighbours: none (idle board). Nothing here is a timing number; the placement is the product's I/O placement."

device() {
    grep -q '\[sx1255' /proc/asound/cards 2>/dev/null || { item card FAIL "ALSA card sx1255 missing"; finish "group3_$STEP"; exit 1; }
    if [ -z "${DEVICE:-}" ]; then
        n=$(arecord -l 2>/dev/null | sed -n 's/^card \([0-9]*\): sx1255 .*, device \([0-9]*\):.*/\1 \2/p' | head -1)
        [ -n "$n" ] && DEVICE="hw:${n% *},${n#* }"
    fi
    [ -n "${DEVICE:-}" ] || { item device FAIL "no capture device of card sx1255"; finish "group3_$STEP"; exit 1; }
}
rec() {   # rec FILE SECONDS [extra i2s_rec args]: one capture, a new stream start; the summary JSON line in $REC_SUMM, exit code in $REC_RC
    local f=$1 s=$2; shift 2
    local args=(--device "$DEVICE" --rate "$RATE" --seconds "$s" --period "$PERIOD" --slave --quiet --out "$f")
    [ -n "${ALSA_RATE:-}" ] && args+=(--alsa-rate "$ALSA_RATE")
    "$I2S_BIN/i2s_rec" "${args[@]}" "$@" 2>/dev/null; REC_RC=$?
}
an() { taskset -c 0-1 chrt -o 0 $AN "$@"; }
tx_off_check() {
    ctl read MODE; m=$(jf 'd["registers"][0]["value"]')
    [ -n "$m" ] && [ $(( m & 0x0c )) = 0 ] && item mode_tx_off PASS "MODE $m: tx_enable 0, driver_enable 0" || item mode_tx_off FAIL "MODE '$m'"
}
watch_start() {   # the temperature watch of group 2 (owner 2026-12-05): at TEMP_STOP_MC or a throttle bit the step stops
    TEMP_STOP_MC=${TEMP_STOP_MC:-75000}; STOPF=$OUT/g3_thermal_stop; TLOG=$OUT/g3_temp.log; rm -f "$STOPF"
    ( while :; do t=$(temp); th=$(vcgencmd get_throttled 2>/dev/null | sed 's/.*=//'); echo "#temp $(date +%T) ${t} mC throttled ${th:-?}" >> "$TLOG"
        if [ "${t:-0}" -ge "$TEMP_STOP_MC" ] 2>/dev/null || { [ -n "$th" ] && [ "$th" != 0x0 ]; }; then
            [ -f "$STOPF" ] || echo "$(date +%T) temp ${t} mC throttled ${th}" > "$STOPF"; fi
        sleep 10; done ) & TEMPMON=$!
    taskset -a -p -c 0 $TEMPMON > /dev/null; chrt -a -o -p 0 $TEMPMON
}
watch_end() {
    kill $TEMPMON 2>/dev/null; wait $TEMPMON 2>/dev/null
    if [ -f "$STOPF" ]; then item thermal FAIL "stopped by the temperature watch at $(cat "$STOPF")"
    else item thermal PASS "below $TEMP_STOP_MC mC, no throttle bit (max $(awk '{print $3}' "$TLOG" 2>/dev/null | sort -n | tail -1) mC)"; fi
}

case "$STEP" in
setup)
    device
    ctl reset
    ctl init-rx-b2; [ "$CTL_RC" = 0 ] && item init PASS "init-rx-b2 (TX off)" || { item init FAIL "rc $CTL_RC"; finish group3_setup; exit 1; }
    ctl read RXFE1; item rx_gains INFO "RXFE1: $(jf 'd["registers"][0]["fields"]')"
    ctl read RXFE2; item rx_filters INFO "RXFE2: $(jf 'd["registers"][0]["fields"]')"
    tx_off_check
    finish group3_setup ;;
tone)
    [ -n "$FREQ" ] && [ -n "$LABEL" ] || { echo "tone needs --freq and --label"; exit 2; }
    device
    ctl freq --rx "$FREQ"; [ "$CTL_RC" = 0 ] || { item freq FAIL "freq --rx $FREQ rc $CTL_RC"; finish group3_tone; exit 1; }
    sleep 0.3
    ctl status; lk=$(jf 'd["status"]["pll_lock_rx"]')
    [ "$lk" = 1 ] && item pll_rx PASS "RX PLL locked at $FREQ MHz" || item pll_rx FAIL "RX PLL lock '$lk' at $FREQ MHz: $(printf '%s' "$CTL_OUT" | cut -c1-200)"
    f=$OUT/g3_tone_$LABEL.i2s; rm -f "$f"
    rec "$f" 1.0
    [ "$REC_RC" = 0 ] && item capture PASS "1 s at $FREQ MHz" || { item capture FAIL "i2s_rec exit $REC_RC"; finish group3_tone; exit 1; }
    m=$(an tone "$f" --offset-hz "$OFFSET_HZ")
    echo "{\"label\": \"$LABEL\", \"freq_mhz\": $FREQ, \"metrics\": $m}" >> "$OUT/g3_tone.jsonl"
    echo "#tone $LABEL $FREQ $m"
    item tone INFO "$m"
    rm -f "$f"
    tx_off_check
    finish group3_tone ;;
starts)
    case "$MODE_" in plain|warmup|reinit|toggle) ;; *) echo "--mode plain|warmup|reinit|toggle"; exit 2 ;; esac
    device
    D=$OUT/g3_starts_$MODE_; rm -rf "$D"; mkdir -p "$D"
    [ "$(df -Pk "$OUT" | awk 'NR==2 {print $4}')" -ge 524288 ] || { item disk FAIL "less than 512 MiB free"; finish "group3_starts_$MODE_"; exit 1; }
    ctl freq --rx "${FREQ:-430.0}"; [ "$CTL_RC" = 0 ] || { item freq FAIL "freq --rx ${FREQ:-430.0} rc $CTL_RC"; finish "group3_starts_$MODE_"; exit 1; }
    sleep 0.3
    watch_start
    secs=0.25; [ "$MODE_" = toggle ] && secs=0.6
    fails=0
    for i in $(seq -w 1 "$N"); do
        [ -f "$STOPF" ] && break
        case "$MODE_" in
            warmup) rec - 0 --frames 128 > /dev/null ;;
            reinit) ctl reset; ctl init-rx-b2; ctl freq --rx "${FREQ:-430.0}"; sleep 0.3 ;;
        esac
        if [ "$MODE_" = toggle ]; then
            rec "$D/s$i.i2s" "$secs" & rp=$!
            sleep 0.3; ctl write MODE 0x01; ctl write MODE 0x03
            wait $rp; REC_RC=$?
        else
            rec "$D/s$i.i2s" "$secs"
        fi
        [ "$REC_RC" = 0 ] || fails=$((fails + 1))
    done
    watch_end
    done_n=$(ls "$D" | wc -l)
    [ "$fails" = 0 ] && item captures PASS "$done_n captures, every i2s_rec exit 0" || item captures FAIL "$fails of $done_n captures with an i2s_rec error"
    if [ "$MODE_" = toggle ]; then
        # before the toggle: frames 2048..40000 (0.27 s), after: from 0.45 s; split each file into two with the analysis's reader
        res=$(taskset -c 0-1 chrt -o 0 python3 - "$D" "$OFFSET_HZ" "$HERE" <<'PY'
import sys, glob, json
sys.path.insert(0, sys.argv[3]); import g3_analyse as G
before, after, frames = [], [], []
for fn in sorted(glob.glob(sys.argv[1] + "/s*.i2s")):
    x, h = G.read_i2s(fn); fs = h["rate"]; frames.append(len(x))
    # before the toggle (at 0.3 s): up to 0.27 s; after: from 0.45 s. A capture that ends earlier (the toggle stops the chip's clocks for a
    # while; the board is the clock slave) is analysed on what it has: "after" = its last 0.1 s, or none (phase None) when shorter than 0.33 s
    before.append(G.tone_metrics(x[:min(int(0.27 * fs), len(x))], fs, float(sys.argv[2]))["phase"] if len(x) > int(0.05 * fs) else None)
    tail = x[int(0.45 * fs):] if len(x) >= int(0.55 * fs) else (x[-int(0.1 * fs):] if len(x) >= int(0.33 * fs) else x[:0])
    after.append(G.tone_metrics(tail, fs, float(sys.argv[2]))["phase"] if len(tail) >= int(0.05 * fs) else None)
pairs = {}
for b_, a_ in zip(before, after): k = "%s->%s" % (b_, a_); pairs[k] = pairs.get(k, 0) + 1
print(json.dumps({"starts": len(before), "frames_min": min(frames), "frames_max": max(frames), "frames_wanted": int(0.6 * 150000),
                  "before": {str(k): before.count(k) for k in (1, -1, 0, None)}, "after": {str(k): after.count(k) for k in (1, -1, 0, None)}, "pairs": pairs}))
PY
)
        echo "#starts_toggle $res"
        item toggle INFO "$res"
        static=$(printf '%s' "$res" | python3 -c 'import sys,json; d=json.load(sys.stdin); print(int(d["after"]["1"] == d["starts"] or d["after"]["-1"] == d["starts"]))')
        [ "$static" = 1 ] && item phase_after_toggle PASS "one phase after every toggle" || item phase_after_toggle FAIL "the phase after the toggle differs between starts"
    else
        res=$(an starts "$D"/s*.i2s --offset-hz "$OFFSET_HZ")
        echo "#starts_$MODE_ $(printf '%s' "$res" | python3 -c 'import sys,json; d=json.load(sys.stdin); d.pop("per_start"); print(json.dumps(d))')"
        printf '%s\n' "$res" > "$OUT/g3_starts_$MODE_.json"
        static=$(printf '%s' "$res" | python3 -c 'import sys,json; d=json.load(sys.stdin); print(int(d["phase_plus"] == d["starts"] or d["phase_minus"] == d["starts"]))')
        cnt=$(printf '%s' "$res" | python3 -c 'import sys,json; d=json.load(sys.stdin); print("%d starts: %d at +offset, %d at -offset, %d undecided, %d unreadable" % (d["starts"], d["phase_plus"], d["phase_minus"], d["undecided"], d["unreadable"]))')
        [ "$static" = 1 ] && item phase_static PASS "$cnt" || item phase_static FAIL "$cnt"
    fi
    rm -rf "$D"
    tx_off_check
    place_vcgencmd_info end
    finish "group3_starts_$MODE_" ;;
end)
    ctl write MODE 0x01
    tx_off_check
    ctl read TXFE1; [ "$(jf 'd["registers"][0]["value"] & 0x7f')" = 0 ] && item txfe1_zero PASS "TXFE1 bits 6-0 = 0" || item txfe1_zero FAIL "TXFE1 not 0"
    finish group3_end ;;
*) echo "usage: group3.sh setup | tone --freq MHZ --label L | starts --mode plain|warmup|reinit|toggle --n N [--freq MHZ] | end"; exit 2 ;;
esac
