#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0084 group 2 (B2 stream, RX only; run B1 of the bench plan). Cabling: J1 terminated 50 ohm, J2 unconnected. Needs group 1 passed and
# apply.sh --with-hat --with-i2s-slave32 applied, reboot, new login: the card "sx1255" must exist. The chip's TX stays off (no --allow-tx).
#   bash group2.sh [--long] [--seconds N]
#   default: sx1255_ctl init-rx-b2, then i2s_rec 10 s; --long: 3600 s with the product load of task 0079 (as cpp-spike/run_board_i2s_loop_pi.sh step
#   long: memory load on cores 0 and 1, idle_bench loop on core 3 FIFO 70, ONE resident demod_bench on core 2 SCHED_OTHER). --seconds N overrides.
#   tools/raspi-board/raspi-run --sync tools/raspi-board/hat0084 --sync tools/sx1255_ctl.py --sync cpp-spike/build-a64/bin hat0084_group2 \
#       bash tools/raspi-board/hat0084/group2.sh [--long]
# Environment: DEVICE (default: the capture device of card sx1255 from `arecord -l`), RATE (150000), ALSA_RATE (unset: ALSA opens the real rate, the
#   Pi driver accepts 8-384 kHz; set 192000 for the dummy rate the slave32 overlay's comments mention), CPP (the 0078 stage folder with idle_bench,
#   demod_bench, jitter), I2S_BIN (the cpp-spike build folder with i2s_rec), PERIOD (128).
# Recording: the 10 s run keeps its file ($WORK/hat0084/g2_10s.i2s, about 12 MB, never committed); the long run streams to /dev/null (4.3 GB),
# the i2s_rec summary JSON gives frames and overruns. Without --allow-gaps an overrun stops the recording (exit 3): that is a FAIL.
set -u
PLACE_CPU=2 PLACE_FIFO=80
HERE=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
WORK_=$(cd "$HERE/../../.." && pwd)
. "$WORK_/cpp/tools/board_placement.sh"     # re-executes this script under taskset -c 2 chrt -f 80 (the I/O thread's core and class)
. "$HERE/lib.sh"
LONG=0 SECS=10
while [ $# -gt 0 ]; do case "$1" in --long) LONG=1; SECS=3600 ;; --seconds) shift; SECS=${1:?} ;; *) echo "unknown argument $1"; exit 2 ;; esac; shift; done
RATE=${RATE:-150000} PERIOD=${PERIOD:-128}
CPP=${CPP:-$WORK/cpp/build-pi78/stage/neon} I2S_BIN=${I2S_BIN:-$WORK/cpp-spike/build-a64/bin}
OUT=$WORK/hat0084; mkdir -p "$OUT"
temp() { cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null || echo na; }
irqs() { grep -i -E "dma|pcm|i2s" /proc/interrupts | tr -s ' '; }
echo "#info date_start $(date -Is)"; echo "#info mode long=$LONG seconds=$SECS rate=$RATE period=$PERIOD"
place_info 2>/dev/null || true
echo "#info governor $(cat /sys/devices/system/cpu/cpu2/cpufreq/scaling_governor)  temp_start_mC $(temp)  load $(cut -d' ' -f1-3 /proc/loadavg)"
place_vcgencmd_info start
echo "Placement: i2s_rec (I/O thread) on core 2, SCHED_FIFO 80 (this script re-executed by board_placement.sh); SPI tool on cores 0-1 SCHED_OTHER; kernel arguments from the board: isolcpus=$(place_cmdline_arg isolcpus) irqaffinity=$(place_cmdline_arg irqaffinity); neighbours: $([ "$LONG" = 1 ] && echo 'memory load cores 0 and 1, idle_bench loop core 3 FIFO 70, resident demod_bench core 2 SCHED_OTHER' || echo 'none (idle board)')"

# the card and the capture device
grep -q '\[sx1255' /proc/asound/cards 2>/dev/null && item card PASS "ALSA card sx1255 present" || { item card FAIL "ALSA card sx1255 missing (slave32 overlay not loaded: apply.sh --with-hat --with-i2s-slave32, reboot)"; finish group2; exit 1; }
if [ -z "${DEVICE:-}" ]; then
    n=$(arecord -l 2>/dev/null | sed -n 's/^card \([0-9]*\): sx1255 .*, device \([0-9]*\):.*/\1 \2/p' | head -1)
    [ -n "$n" ] && DEVICE="hw:${n% *},${n#* }"
fi
[ -n "${DEVICE:-}" ] && item device PASS "capture device $DEVICE" || { item device FAIL "no capture device of card sx1255 in arecord -l"; finish group2; exit 1; }
[ "$(df -Pk "$OUT" | awk 'NR==2 {print $4}')" -ge 262144 ] || { item disk FAIL "less than 256 MiB free below $OUT"; finish group2; exit 1; }

# the chip first (the Pi is the clock consumer: BCLK / WS must run before a stream is opened, else "FIFO clear timed out")
ctl reset
ctl init-rx-b2;  [ "$CTL_RC" = 0 ] && item init PASS "init-rx-b2: MODE ref+rx, IISM B2 150 kS/s 32-bit slots, TX off" || { item init FAIL "rc $CTL_RC: $(printf '%s' "$CTL_OUT" | cut -c1-300)"; finish group2; exit 1; }
sleep 0.2
ctl read DIG_BRIDGE; fl=$(jf 'd["registers"][0]["fields"]["iism_status_flag"]')
[ "$fl" = 0 ] && item iism_flag_before PASS "IISM_status_flag 0 before the stream" || item iism_flag_before FAIL "IISM_status_flag $fl before the stream (factors force IISM off)"

# the load of the long run
pids=""
if [ "$LONG" = 1 ]; then
    for c in 0 1; do taskset -c $c chrt -o 0 "$CPP/jitter" --memload "$SECS" > /dev/null 2>&1 & pids="$pids $!"; done
    ( end=$((SECONDS + SECS)); while [ $SECONDS -lt $end ]; do taskset -c 3 chrt -f 70 "$CPP/idle_bench" idle --seconds 30 > /dev/null 2>&1; done ) & pids="$pids $!"
    taskset -c 2 chrt -o 0 "$CPP/demod_bench" --bytes 7936 --rate 0 --mode 0 --reps 100000 > /dev/null 2>&1 & pids="$pids $!"
    echo "#info loads pids:$pids"
fi
# temperature watch (owner 2026-12-05: stop before the throttle limit; the HAT raises the idle temperature to about 60 degC):
# every 10 s one #temp line; at TEMP_STOP_MC (75000 = 5 degC below the soft limit 80) or any throttle bit the recording and the loads stop
TEMP_STOP_MC=${TEMP_STOP_MC:-75000}; STOPF=$OUT/g2_thermal_stop; TLOG=$OUT/g2_temp.log; rm -f "$STOPF" "$TLOG"
( while :; do
    t=$(temp); th=$(vcgencmd get_throttled 2>/dev/null | sed 's/.*=//'); echo "#temp $(date +%T) ${t} mC throttled ${th:-?}" | tee -a "$TLOG"
    if [ "${t:-0}" -ge "$TEMP_STOP_MC" ] 2>/dev/null || { [ -n "$th" ] && [ "$th" != 0x0 ]; }; then
        [ -f "$STOPF" ] || echo "$(date +%T) temp ${t} mC throttled ${th}" > "$STOPF"; fi
    # once the limit was hit: stop the recorder (and keep doing so until this watch is killed after it returned)
    if [ -f "$STOPF" ]; then pkill -INT -u "$(id -u)" -x i2s_rec; sleep 1; else sleep 10; fi; done ) & TEMPMON=$!
taskset -a -p -c 0 $TEMPMON > /dev/null; chrt -a -o -p 0 $TEMPMON   # the watch on bookkeeping core 0, SCHED_OTHER (not the I/O core)
irqs | sed 's/^/#irq_before /'
IR0=$(mktemp); irqs > "$IR0"
RECARGS=(--device "$DEVICE" --rate "$RATE" --seconds "$SECS" --period "$PERIOD" --slave)
[ -n "${ALSA_RATE:-}" ] && RECARGS+=(--alsa-rate "$ALSA_RATE")
SUMM=$(mktemp)
T0=$(date +%s.%N)
if [ "$LONG" = 1 ]; then "$I2S_BIN/i2s_rec" "${RECARGS[@]}" --out - 2> "$SUMM" > /dev/null; rc=$?
else rm -f "$OUT/g2_10s.i2s"; "$I2S_BIN/i2s_rec" "${RECARGS[@]}" --out "$OUT/g2_10s.i2s" 2> "$SUMM"; rc=$?; fi
T1=$(date +%s.%N)
kill $TEMPMON 2>/dev/null; wait $TEMPMON 2>/dev/null
[ -n "$pids" ] && { kill $pids 2>/dev/null; pkill -P $$ 2>/dev/null; wait 2>/dev/null; }
echo "#i2s_rec exit $rc"; sed 's/^/#i2s_rec /' "$SUMM"
irqs | sed 's/^/#irq_after /'
python3 - "$IR0" <<'PY'
import sys, subprocess, re
def parse(txt):
    d = {}
    for l in txt.splitlines():
        m = re.match(r"\s*(\S+?):\s+((?:\d+\s+){4})(.*)", l)
        if m: d[m.group(1) + " " + m.group(3).strip()] = [int(x) for x in m.group(2).split()]
    return d
a = parse(open(sys.argv[1]).read())
b = parse(subprocess.run("grep -i -E 'dma|pcm|i2s' /proc/interrupts | tr -s ' '", shell=True, capture_output=True, text=True).stdout)
for k in b:
    if k in a: print("#irq_delta", k, "per core", [y - x for x, y in zip(a[k], b[k])])
PY
rm -f "$IR0"
[ "$rc" = 0 ] && item i2s_rec PASS "exit 0, no overrun" || item i2s_rec FAIL "i2s_rec exit $rc (3 = overrun stopped the recording, 4 = read error, 2 = open error)"
ov=$(sed -n 's/.*"overruns": *\([0-9]*\).*/\1/p' "$SUMM" | head -1); fr=$(sed -n 's/.*"frames": *\([0-9]*\).*/\1/p' "$SUMM" | head -1)
want=$((SECS * RATE))
[ "${ov:-x}" = 0 ] && item overruns PASS "0 overruns (xruns)" || item overruns FAIL "overruns '${ov:-not in summary}'"
[ -n "$fr" ] && [ "$fr" -ge $((want * 999 / 1000)) ] && item frames PASS "$fr frames of $want wanted" || item frames FAIL "frames '${fr:-?}' of $want wanted"
if [ -f "$STOPF" ]; then item thermal FAIL "stopped by the temperature watch at $(cat "$STOPF") (limit $TEMP_STOP_MC mC): needs a fan"
else item thermal PASS "below $TEMP_STOP_MC mC and no throttle bit for the whole run (max $(awk '{print $3}' "$TLOG" 2>/dev/null | sort -n | tail -1) mC)"; fi
# the real rate (ALSA may be opened with a placeholder rate): frames over the wall time of the recording (includes the stream start, < 0.1 s)
rr=$(python3 -c "import sys; f, t = int(sys.argv[1] or 0), float(sys.argv[3]) - float(sys.argv[2]); print('%.0f %.3f' % (f / t if t > 0 else 0, t))" "${fr:-0}" "$T0" "$T1")
echo "#rate_measured ${rr% *} frames/s over ${rr#* } s wall time"
python3 -c "import sys; sys.exit(0 if abs(float(sys.argv[1]) / float(sys.argv[2]) - 1) < 0.02 else 1)" "${rr% *}" "$RATE" && item real_rate PASS "${rr% *} frames/s over ${rr#* } s (want $RATE within 2 %)" || item real_rate FAIL "${rr% *} frames/s over ${rr#* } s (want $RATE)"
# the chip's side after the stream
ctl read DIG_BRIDGE; fl=$(jf 'd["registers"][0]["fields"]["iism_status_flag"]')
[ "$fl" = 0 ] && item iism_flag_after PASS "IISM_status_flag 0 after the stream" || item iism_flag_after FAIL "IISM_status_flag $fl after the stream"
ctl status; [ "$(jf 'd["status"]["xosc_ready"]')" = 1 ] && item xosc_after PASS "xosc_ready after the stream" || item xosc_after FAIL "xosc_ready lost: $(printf '%s' "$CTL_OUT" | cut -c1-200)"
# the 10 s file: are the words alive (not all zero, not stuck)? Report only; the content is judged in group 3
if [ "$LONG" = 0 ] && [ -f "$OUT/g2_10s.i2s" ]; then
    python3 - "$OUT/g2_10s.i2s" <<'PY'
import sys, array
raw = open(sys.argv[1], "rb").read()[64:]
n = len(raw) // 8 * 2
a = array.array("i"); a.frombytes(raw[:n * 4])
for name, ch in (("slot0", a[0::2]), ("slot1", a[1::2])):
    vals = [v >> 8 for v in ch[::50]]                  # 24-bit values, every 50th frame
    m = sum(vals) / len(vals); rms = (sum((v - m) ** 2 for v in vals) / len(vals)) ** 0.5
    print("#words %s: %d frames, mean %.1f, rms %.1f (24-bit units), min %d, max %d, distinct %d" % (name, len(ch), m, rms, min(vals), max(vals), len(set(vals))))
PY
fi
# end state: stop the chip's clocks (ref only), TX still off
ctl write MODE 0x01
ctl read MODE; m=$(jf 'd["registers"][0]["value"]')
[ -n "$m" ] && [ $(( m & 0x0c )) = 0 ] && item mode_tx_off PASS "MODE $m at the end: tx_enable 0, driver_enable 0" || item mode_tx_off FAIL "MODE '$m' at the end"
ctl read TXFE1; [ "$(jf 'd["registers"][0]["value"] & 0x7f')" = 0 ] && item txfe1_zero PASS "TXFE1 bits 6-0 = 0" || item txfe1_zero FAIL "TXFE1 not 0"
place_vcgencmd_info end
echo "#info temp_end_mC $(temp)  date_end $(date -Is)  load $(cut -d' ' -f1-3 /proc/loadavg)"
rm -f "$SUMM"
finish group2
