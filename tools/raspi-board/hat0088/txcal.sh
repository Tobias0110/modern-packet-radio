#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0088 part C (SX1255 TX LO / DC calibration), the board side; the pattern of hat0084/group4.sh. CONDUCTED ONLY, the owner does all cabling:
# ONE setup for all of C: J2 -> 20 dB pads (>= 1 W) -> FSU (FSU attenuation 20 dB, level offset = pads), J1 terminated 50 ohm (README.md).
# PA control: option (b), JP1 open: GPIO23 (ALLOW_RX) held low, GPIO22 (ALLOW_TX) switches the chip's TX supply VBAT3, ONLY through tools/hat_pa.py.
# The PC driver bench/hat_txcal.py calls the steps below; nothing here is started without the owner's go.
#   bash txcal.sh setup [--freq-mhz F] [--tx-offset-hz 0|20000] [--rx-lna N --rx-pga N]
#        hat_pa safe, chip reset, init-rx-b2, TX LO on F, RX LO on F - offset (the TX LO stays on the wanted frequency; the leakage then appears at
#        +offset in the RX baseband), RXFE1 (default the LOWEST RX gain: LNA code 6 = -48 dB, PGA 0), TXFE1 0x00, MODE 0x03 (TX bits 0) read back;
#        prints "#hat <field> = <value>" from /proc/device-tree/hat (read only; absent with force_eeprom_read=0) and "#words" (the carrier words)
#   bash txcal.sh burst [--i-dc X] [--q-dc Y] (--dbfs L [--tone-hz F] | --zeros) [--dac-gain D] [--mixer-gain M] --seconds S
#                       [--rfloop] [--mode-bits tx-driver|tx-only] [--rec] [--rx-lna N --rx-pga N] [--pred-dbm P] [--swap-slots]
#        one burst of S (<= 10) seconds: the stream = the constant (X, Y) in full-scale units added to zeros or to a tone (txcal_stream.py; refused
#        if max(|X|, |Y|) + tone peak > 0.98 FS or an offset above 0.9 FS); TXFE1 = (D << 4) | M; --rfloop sets CK_SEL.rf_loopback_en (bit 2) for
#        the burst. GPIO22 is HIGH in every burst (hat_pa run --tx), also with --rfloop (owner, task 0088 C.1: the loop taps the TX driver, which
#        needs VBAT3). MODE in the burst: --mode-bits tx-driver (default) = 0x0F (ref_enable, rx_enable, tx_enable bit 2, driver_enable bit 3);
#        tx-only = 0x07 (driver_enable 0): the variant that answers the open question 7 (does the loop need the driver, does J2 stay quiet).
#        --rec captures the RX (i2s_rec, core 3 FIFO 80) 0.7 s into the burst for S - 1.5 s and prints "#loop {metrics}" (sx1255_txcal.py metrics:
#        the leakage line at +offset or the DC with offset 0, the tone at offset + F, peak, floor); the capture is deleted. --rx-lna / --rx-pga
#        rewrite RXFE1 before the burst (not a TX register). The board refuses a burst whose J2 prediction (--pred-dbm from the PC, else the group 4b
#        model with the leakage scaling with the gain) is above +10 dBm.
#        Task 0089 (J2 -> 40 dB -> J1, no FSU; bench/hat_0089.py): [--pattern "I,Q,s;..."] the stream is a repeated offset pattern (no tone) and
#        "#loop" carries the phasor of every state ("states"); [--tones F1,F2] several tones at --dbfs each (the line table "lines": LO, tones,
#        TX images, RX mirrors); [--iq-gain-db G --iq-phase-deg P] an I/Q imbalance applied to the tones; [--txfe2 V] TXFE2 (tx_mixer_tank_cap
#        bits 5-3, tx_mixer_tank_res bits 2-0) written in _burst before the TX bits and put back to the chip's measured reset value 0x1F on every way out.
#   bash txcal.sh delay [--rfloop | --digloop] [--dbfs L] [--tone-hz F0] [--dac-gain D --mixer-gain M] [--mode-bits ...] [--rx-lna N --rx-pga N]
#                       [--pred-dbm P] [--starts N] [--batch B] [--keep K]
#        Task 0089 C.1 (HAT group 5, chip delays): N (default 100) fresh linked duplex starts (cpp-spike i2s_duplex --play-file, core 2 FIFO 80, the
#        product's I/O thread placement), each playing the group 5 stream of g5_delay.py (3 markers at -dbfs peak 100 ms apart, a zeros window
#        for detector 1, a tone at +F0 for detector 2; 0.48 s) and capturing it plus 60 ms. The starts run in batches of B (default 25, at most 40,
#        at most 60 s of TX per batch), each batch ONE `hat_pa run --tx` child (_burst --starts); between the starts of a batch the chip's TX bits
#        stay set (the I2S data line idles at zeros: the LO line only); the temperature is read before every start (75 degC stops). After each
#        batch (TX off) g5_delay.py analyse prints one "#g5 {json}" line per start (delay, slot phase, detectors, levels) and deletes the captures
#        from index K (default 5) on. --rfloop: the chip's RF loopback (MODE 0x0F + rf_loopback_en; the cable path may add, same delay); without
#        it: the cable path J2 -> pads -> J1 (+ the on-board leak); --digloop: CK_SEL.dig_loopback_en with --mode-bits rx-only (MODE 0x03, the chip's
#        TX off: nothing at J2) or tx-only (0x07). Captures in $OUT/g5cap/ (cap_NNN.i2sf + .json, deleted from K on).
#   bash txcal.sh play --file F [--dac-gain D --mixer-gain M] [--mode-bits ...] [--rx-lna N --rx-pga N] [--pred-dbm P] [--starts N] [--batch B]
#                      [--fsu-cabling --j2-limit-dbm L] [--driver-toggle ON_MS,OFF_MS] [--xrun-continue] [--duplex-other] [--loop-seconds S]
#        Task 0090 (group 6, H1 / H2): play a stream FILE built on the PC (the C++ TX build of the ladder bursts, a 64-QAM spectrum stream; the
#        correction c(g) is already inside the file). The file is checked first (txcal_stream.py --check: per-component peak <= 0.98 FS, at most
#        10 s, 150 kS/s) and its envelope peak is predicted at J2 like a tone (sx1255_txcal.py predict, the PC's --pred-dbm or the model). Without
#        --starts: one i2s_play burst of the file (the FSU reads J2 meanwhile). With --starts N: N linked duplex starts (i2s_duplex --play-file,
#        the RX captures the file plus 60 ms), in batches of B (at most 40 starts and 60 s of TX per hat_pa child, as `delay`); the captures stay
#        in $OUT/playcap/cap_NNN.i2sf (+ .json) for the PC (raspi-sync-down) and are deleted by the next play. --fsu-cabling --j2-limit-dbm L
#        (L <= +22 dBm, J2_FSU_LIMIT_DBM): only for H2 with J2 -> >= 20 dB pads -> FSU and J1 terminated; refused together with --starts (the
#        RX path is J1: its -30 dBm limit stands).
#        Task 0092 H.2: --loop-seconds S (60..3700): ONE linked duplex start for S seconds, the file played cyclically (i2s_duplex --loop-seconds,
#        --snap-every-s 240, --xrun-continue, --tail-ms 25, --max-lock-mb 120: xruns are recovered, counted and time-stamped), one hat_pa child;
#        the temperature is read every 5 s (75 degC stops the start), the threads of cores 2 / 3 are logged every 300 s (#loop_ps) and at the end;
#        snapshots (one file cycle + tail every 240 s) in $OUT/playcap/cap_sKKK.i2sf, the summary in $OUT/playcap/cap.json.
#   bash txcal.sh rxfloor --seconds S [--supply] [--rx-lna N --rx-pga N] [--save NAME]   RX capture with the chip's TX bits 0: GPIO22 low, or high with --supply
#        (VBAT3 on: what the always-on state costs the receiver); "#loop {metrics}" as above; task 0091 L: --save NAME keeps the capture as
#        $OUT/playcap/NAME.i2sf for the PC (the directory is wiped by the next play --starts)
#   bash txcal.sh end                         MODE 0x01, TX bits, loopback bits and TXFE1 read back 0, TXFE2 at reset (0x1F), hat_pa safe, hat_pa
#                                             status must say row 1
#   bash txcal.sh _burst FILE S --txfe1 V --mode V [--txfe2 V] [--rec F] [--rfloop] [--swap-slots]   INTERNAL: only as the child of `hat_pa.py run --tx`
#                        [--starts N --capdir DIR --first K] [--digloop]   (delay: N duplex starts of the S-second FILE instead of one i2s_play)
#                        [--loop L --capdir DIR]   (play --loop-seconds: one duplex start of L seconds, the FILE cycled)
# The chip's TX bits are set ONLY inside _burst (the only place with --allow-tx); the top-level trap (EXIT, TERM, INT, HUP) writes the TX bits,
# the loopback bits and TXFE1 off, TXFE2 back to reset, and runs hat_pa safe on every way out, installed before the step dispatch. Summary JSON:
# $WORK/hat0088_txcal_<step>_summary.json. Marker lines as group4.sh (#tx on, #play started, #tx off, #temp_start / #temp_end, #pll) plus #loop.
# Environment: DEVICE, PLAY_DEVICE, RATE (150000), ALSA_RATE (192000 placeholder), I2S_BIN, PERIOD (128), TEMP_STOP_MC (75000).
set -u
PLACE_CPU=0,1 PLACE_FIFO=1     # task 0091 U: the control shell on the bookkeeping cores (on core 2 FIFO 80 its forks blocked the I/O core for 16-150 ms); the I/O programs are pinned explicitly
H88=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
WORK_=$(cd "$H88/../../.." && pwd)
[ "${1:-}" = _burst ] && export PLACE_NOT_PRODUCT=1
. "$WORK_/cpp/tools/board_placement.sh"     # re-executes this script under taskset -c 0,1 chrt -f 1 (control only)
. "$H88/../hat0084/lib.sh"                  # item / finish / ctl / jf (lib.sh sets its own HERE: this script uses H88)
SUMMARY_PREFIX=hat0088
HAT_PA=$WORK/tools/hat_pa.py
TXCAL_PY=$WORK/tools/sx1255_txcal.py
STEP=${1:-}; shift || true
FREQ_MHZ=430.0 TX_OFFSET_HZ=0 RX_LNA="" RX_PGA="" IDC=0 QDC=0 DBFS="" TONE_HZ=10000 ZEROS=0 DACG=0 MIXG=0 SECS="" RFLOOP=0 MODEB=tx-driver REC=0
PRED="" SWAP=0 SUPPLY=0 PATTERN="" TONES="" IQG=0 IQP=0 TXFE2V="" STARTS=100 BATCH=25 KEEP=5 DIGLOOP=0
PLAYFILE="" STARTS_SET=0 FSU_CABLING=0 J2LIM="" SAVE="" DRV="" XRC=0 DOTHER=0 LOOPSECS=""
TXFE2_RESET=31                          # 0x1F: tx_mixer_tank_cap 3, tx_mixer_tank_res 7: read after a hardware reset on hat-4206e123 (2026-12-09); the datasheet / sx1255_ctl.RESET say 0x24; every 0088 measurement ran at 0x1F
while [ $# -gt 0 ]; do case "$1" in
    --freq-mhz) shift; FREQ_MHZ=${1:?} ;; --tx-offset-hz) shift; TX_OFFSET_HZ=${1:?} ;; --rx-lna) shift; RX_LNA=${1:?} ;; --rx-pga) shift; RX_PGA=${1:?} ;;
    --i-dc) shift; IDC=${1:?} ;; --q-dc) shift; QDC=${1:?} ;; --dbfs) shift; DBFS=${1:?} ;; --tone-hz) shift; TONE_HZ=${1:?} ;; --zeros) ZEROS=1 ;;
    --dac-gain) shift; DACG=${1:?} ;; --mixer-gain) shift; MIXG=${1:?} ;; --seconds) shift; SECS=${1:?} ;; --rfloop) RFLOOP=1 ;;
    --mode-bits) shift; MODEB=${1:?} ;; --rec) REC=1 ;; --pred-dbm) shift; PRED=${1:?} ;; --swap-slots) SWAP=1 ;; --supply) SUPPLY=1 ;;
    --pattern) shift; PATTERN=${1:?} ;; --tones) shift; TONES=${1:?} ;; --iq-gain-db) shift; IQG=${1:?} ;; --iq-phase-deg) shift; IQP=${1:?} ;;
    --txfe2) shift; TXFE2V=${1:?} ;;
    --save) shift; SAVE=${1:?} ;; --driver-toggle) shift; DRV=${1:?} ;; --xrun-continue) XRC=1 ;; --duplex-other) DOTHER=1 ;;
    --loop-seconds) shift; LOOPSECS=${1:?} ;;
    --file) shift; PLAYFILE=${1:?} ;; --fsu-cabling) FSU_CABLING=1 ;; --j2-limit-dbm) shift; J2LIM=${1:?} ;;
    --starts) shift; STARTS=${1:?}; STARTS_SET=1 ;; --batch) shift; BATCH=${1:?} ;; --keep) shift; KEEP=${1:?} ;; --digloop) DIGLOOP=1 ;;
    *) if [ "$STEP" = _burst ]; then break; fi; echo "unknown argument $1"; exit 2 ;; esac; shift; done
RATE=${RATE:-150000} PERIOD=${PERIOD:-128}
ALSA_RATE=${ALSA_RATE-192000}
I2S_BIN=${I2S_BIN:-$WORK/cpp-spike/build-a64/bin}
TEMP_STOP_MC=${TEMP_STOP_MC:-75000}
OUT=$WORK/hat0088; mkdir -p "$OUT"
MARKS=$OUT/txcal_marks.log
STATE=$OUT/txcal_state.env              # written by setup: the offset of the LOs (the analysis of --rec needs it)
FINAL_MODE=keep
BG_PIDS=""
temp() { cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null || echo 0; }
pa() { taskset -c 0-1 chrt -o 0 python3 "$HAT_PA" "$@"; }
py() { taskset -c 0-1 chrt -o 0 python3 "$@"; }
mark() { echo "$*"; echo "$*" >> "$MARKS"; }

# ---- the way out of every step: TX bits off first, then the PA-control lines (GPIO22 low first, inside hat_pa) -----------------------------------
chip_tx_off() {      # MODE TX bits cleared (MODE FINAL_MODE in `end`), CK_SEL loopback bits cleared, TXFE1 0x00, TXFE2 at reset, read back
    if [ "$FINAL_MODE" = 0x01 ]; then ctl write MODE 0x01
    else ctl read MODE; local m0; m0=$(jf 'd["registers"][0]["value"]')
        if [ -n "$m0" ]; then [ $(( m0 & 0x0c )) != 0 ] && ctl write MODE $(( m0 & ~0x0c )); else ctl write MODE 0x01; fi
    fi
    ctl read CK_SEL; local ck; ck=$(jf 'd["registers"][0]["value"]')
    if [ -n "$ck" ] && [ $(( ck & 0x0c )) != 0 ]; then ctl write CK_SEL $(( ck & ~0x0c )); fi
    ctl write TXFE1 0x00
    ctl read TXFE2; local t2; t2=$(jf 'd["registers"][0]["value"]')
    [ "$t2" != "$TXFE2_RESET" ] && ctl write TXFE2 "$TXFE2_RESET"
    ctl read MODE; local m; m=$(jf 'd["registers"][0]["value"]')
    if [ -n "$m" ] && [ $(( m & 0x0c )) = 0 ]; then echo "#trap TX bits off (MODE $m)"; else echo "#trap WARNING: MODE '$m' after the TX-off write"; fi
    ctl read TXFE2; t2=$(jf 'd["registers"][0]["value"]')
    if [ "$t2" = "$TXFE2_RESET" ]; then echo "#trap TXFE2 at reset ($t2)"; else echo "#trap WARNING: TXFE2 '$t2' after the reset write"; fi
}
on_exit() {
    local rc=$?
    trap - EXIT TERM INT HUP
    if [ -n "$BG_PIDS" ]; then kill $BG_PIDS 2>/dev/null; wait $BG_PIDS 2>/dev/null; fi
    chip_tx_off
    if [ "$STEP" != _burst ]; then pa safe 2>&1 | tail -n 3; fi
    [ "$STEP" = _burst ] && mark "#tx off $(date +%s.%N)"
    rm -f "$ITEMS"
    exit $rc
}
trap on_exit EXIT                    # installed before any step runs (a test checks the order)
trap 'exit 143' TERM
trap 'exit 130' INT
trap 'exit 129' HUP

echo "#info date_start $(date -Is) step $STEP freq $FREQ_MHZ offset $TX_OFFSET_HZ i $IDC q $QDC dbfs ${DBFS:-} zeros $ZEROS dac $DACG mixer $MIXG seconds ${SECS:-} rfloop $RFLOOP mode $MODEB rec $REC"
echo "#info governor $(cat /sys/devices/system/cpu/cpu2/cpufreq/scaling_governor 2>/dev/null)  temp_start_mC $(temp)  load $(cut -d' ' -f1-3 /proc/loadavg)"
place_vcgencmd_info start
echo "Placement: i2s_play (I/O thread) on core 2, SCHED_FIFO 80; i2s_rec (--rec, rxfloor) on core 3, SCHED_FIFO 80; i2s_duplex (play --starts) on core 2, SCHED_FIFO 80; this script (control only) re-executed by board_placement.sh on cores 0-1 SCHED_FIFO 1 (task 0091; before: core 2 FIFO 80) (_burst: cores 0-1 SCHED_OTHER as the child of hat_pa, the I/O processes pinned explicitly); SPI tool, hat_pa, stream generation and analysis on cores 0-1 SCHED_OTHER; kernel arguments from the board: isolcpus=$(place_cmdline_arg isolcpus) irqaffinity=$(place_cmdline_arg irqaffinity); neighbours: none (idle board). Nothing here is a timing number; the level measurements do not depend on the placement."

device() {
    grep -q '\[sx1255' /proc/asound/cards 2>/dev/null || { item card FAIL "ALSA card sx1255 missing"; finish "txcal_$STEP"; exit 1; }
    if [ -z "${DEVICE:-}" ]; then
        n=$(arecord -l 2>/dev/null | sed -n 's/^card \([0-9]*\): sx1255 .*, device \([0-9]*\):.*/\1 \2/p' | head -1)
        [ -n "$n" ] && DEVICE="hw:${n% *},${n#* }"
    fi
    [ -n "${DEVICE:-}" ] || { item device FAIL "no capture device of card sx1255"; finish "txcal_$STEP"; exit 1; }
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
    ctl read TXFE2; [ "$(jf 'd["registers"][0]["value"]')" = "$TXFE2_RESET" ] && item txfe2_reset PASS "TXFE2 = 0x1F (measured reset: tank cap 3, res 7)" || item txfe2_reset FAIL "TXFE2 '$(jf 'd["registers"][0]["value"]')' not at reset 0x1F"
}
pa_row1() {
    local o; o=$(pa status 2>&1); local rc=$?
    echo "#pa_status $o"
    if [ $rc = 0 ] && printf '%s' "$o" | grep -q '"row": 1'; then item pa_row1 PASS "GPIO22 low, GPIO23 low (row 1): $o"; return 0; fi
    item pa_row1 FAIL "rc $rc: $o"; return 1
}
need_secs() {
    [ -n "$SECS" ] && awk -v s="$SECS" -v m="$1" 'BEGIN{exit !(s > 0 && s <= m)}' || { echo "--seconds S with 0 < S <= $1 needed (got '${SECS:-}')"; exit 2; }
}
need_level() {
    [ "$ZEROS" = 1 ] && [ -n "$DBFS" ] && { echo "give exactly one of --dbfs and --zeros"; exit 2; }
    if [ -n "$PATTERN" ]; then [ -z "$DBFS" ] || { echo "--pattern takes no tone (--dbfs)"; exit 2; }; return 0; fi
    [ "$ZEROS" = 1 ] && return 0
    [ -n "$DBFS" ] && awk -v s="$DBFS" 'BEGIN{exit !(s <= 0 && s >= -100)}' || { echo "--dbfs X with -100 <= X <= 0 (or --zeros) needed (got '${DBFS:-}')"; exit 2; }
}
need_gains() {       # tx_dac_gain 0..3 (4..7 are test modes, refused), tx_mixer_gain 0..15; MODE variant
    [[ "$DACG" =~ ^[0-3]$ ]] && [[ "$MIXG" =~ ^([0-9]|1[0-5])$ ]] || { echo "--dac-gain 0..3 and --mixer-gain 0..15 (got $DACG, $MIXG)"; exit 2; }
    case "$MODEB" in tx-driver) MODEV=0x0F ;; tx-only) MODEV=0x07 ;; rx-only) MODEV=0x03 ;; *) echo "--mode-bits tx-driver|tx-only|rx-only"; exit 2 ;; esac
    [ "$MODEV" = 0x03 ] && [ "$DIGLOOP" != 1 ] && { echo "--mode-bits rx-only only with --digloop (the delay step's digital loopback)"; exit 2; }
    TXFE1V=$(( (DACG << 4) | MIXG ))
}
rx_gain() {          # RXFE1 = lna << 5 | pga << 1 (rx_zin_200 0); not a TX register (the TX guard does not apply)
    [ -z "$RX_LNA$RX_PGA" ] && return 0
    [[ "$RX_LNA" =~ ^[1-6]$ ]] && [[ "$RX_PGA" =~ ^([0-9]|1[0-5])$ ]] || { echo "--rx-lna 1..6 and --rx-pga 0..15 together (got '$RX_LNA', '$RX_PGA')"; exit 2; }
    ctl write RXFE1 $(( (RX_LNA << 5) | (RX_PGA << 1) ))
    ctl read RXFE1; item rx_gains INFO "RXFE1: $(jf 'd["registers"][0]["fields"]')"
}
rec3() {      # rec3 FILE SECONDS: a capture on core 3, FIFO 80 (a second I2S stream of the same card)
    local args=(--device "$DEVICE" --rate "$RATE" --seconds "$2" --period "$PERIOD" --slave --quiet --out "$1")
    [ -n "${ALSA_RATE:-}" ] && args+=(--alsa-rate "$ALSA_RATE")
    taskset -c 3 chrt -f 80 "$I2S_BIN/i2s_rec" "${args[@]}" 2>/dev/null
}
loop_metrics() {     # loop_metrics FILE [TONE_HZ]: the "#loop" line from sx1255_txcal.py metrics (offset from the setup state)
    local off=0; [ -f "$STATE" ] && off=$(sed -n 's/^TX_OFFSET_HZ=//p' "$STATE")
    local t=(); [ -n "${2:-}" ] && t=(--tone-hz "$2")
    [ -n "$TONES" ] && t+=(--tones "$TONES")              # task 0089: the line table
    if [ -n "$PATTERN" ]; then t+=(--pattern-s "$(printf '%s' "$PATTERN" | tr ';' '\n' | awk -F, 'NF == 3 {printf "%s%s", (n++ ? "," : ""), $3}')"); fi
    local m; m=$(py "$TXCAL_PY" metrics --file "$1" --tx-offset-hz "${off:-0}" "${t[@]}")
    echo "#loop $m"; item loop INFO "$m"
}

# ---- the only place where the chip's TX bits are switched on ------------------------------------------------------------------------------------
burst_evidence() {      # GPIO22 output HIGH and GPIO23 output low (always: rfloop runs with VBAT3 on here), the parent must be hat_pa.py run
    local pins; pins=$(pinctrl get 22,23 2>&1)
    echo "#evidence $(printf '%s' "$pins" | tr '\n' ' ')"
    printf '%s\n' "$pins" | grep -Eq "^ *22: +op .*\| +hi( |$)" && printf '%s\n' "$pins" | grep -Eq "^ *23: +op .*\| +lo( |$)" \
        || { echo "REFUSED: pinctrl does not show GPIO22 as output high and GPIO23 as output low"; return 1; }
    local parent; parent=$(ps -o args= -p "$PPID" 2>/dev/null)
    case "$parent" in *hat_pa.py*run*) ;; *) echo "REFUSED: the parent process is '$parent', not hat_pa.py run"; return 1 ;; esac
    return 0
}
burst() {      # _burst FILE SECONDS --txfe1 V --mode V [--txfe2 V] [--rec FILE] [--rfloop] [--swap-slots] [--starts N --capdir DIR --first K] [--digloop]
    trap on_exit EXIT; trap 'exit 143' TERM; trap 'exit 130' INT; trap 'exit 129' HUP
    local file=${1:?} secs=${2:?} recf="" rfloop=0 swap=() txfe1="" mode="" txfe2="" starts="" capdir="" first=0 digloop=0 drv="" xrc=0 dother=0 loops=""; shift 2
    while [ $# -gt 0 ]; do case "$1" in
        --rec) shift; recf=${1:?} ;; --rfloop) rfloop=1 ;; --swap-slots) swap=(--swap-slots) ;; --txfe1) shift; txfe1=${1:?} ;; --mode) shift; mode=${1:?} ;;
        --txfe2) shift; txfe2=${1:?} ;;
        --starts) shift; starts=${1:?} ;; --capdir) shift; capdir=${1:?} ;; --first) shift; first=${1:?} ;; --digloop) digloop=1 ;;
        --drv) shift; drv=${1:?} ;; --xrun-continue) xrc=1 ;; --duplex-other) dother=1 ;; --loop) shift; loops=${1:?} ;;
        *) echo "_burst: unknown argument $1"; exit 2 ;; esac; shift; done
    local drv_on="" drv_off=""
    if [ -n "$drv" ]; then
        drv_on=${drv%,*}; drv_off=${drv#*,}
        [[ "$drv_on" =~ ^[0-9]+$ ]] && [[ "$drv_off" =~ ^[0-9]+$ ]] && [ "$drv_on" -lt "$drv_off" ] || { echo "REFUSED: --drv ON_MS,OFF_MS (integers, ON < OFF)"; exit 2; }
        case "$mode" in 7|0x07) ;; *) echo "REFUSED: --drv needs --mode 0x07"; exit 2 ;; esac
        [ -n "$starts" ] || { echo "REFUSED: --drv only with --starts"; exit 2; }
    fi
    awk -v s="$secs" 'BEGIN{exit !(s > 0 && s <= 10)}' || { echo "REFUSED: a burst is at most 10 s (got $secs)"; exit 2; }
    case "$mode" in 15|7|0x0F|0x0f|0x07) ;; 3|0x03) [ "$digloop" = 1 ] || { echo "REFUSED: --mode 0x03 only with --digloop"; exit 2; } ;;
        *) echo "REFUSED: --mode must be 0x0F or 0x07 (0x03 with --digloop; got '$mode')"; exit 2 ;; esac
    [ "$digloop" = 1 ] && [ "$rfloop" = 1 ] && { echo "REFUSED: --digloop and --rfloop together"; exit 2; }
    if [ -n "$starts" ]; then       # the delay step: N duplex starts, bounded: at most 40 starts and 60 s of TX in this child
        [[ "$starts" =~ ^[0-9]+$ ]] && [ "$starts" -ge 1 ] && [ "$starts" -le 40 ] || { echo "REFUSED: --starts 1..40 per child (got '$starts')"; exit 2; }
        awk -v n="$starts" -v s="$secs" 'BEGIN{exit !(n * (s + 0.6) <= 60)}' || { echo "REFUSED: $starts starts of $secs s exceed 60 s of TX in one child"; exit 2; }
        [ -n "$capdir" ] && [ -d "$capdir" ] && [[ "$first" =~ ^[0-9]+$ ]] || { echo "REFUSED: --capdir DIR (existing) and --first K needed with --starts"; exit 2; }
        [ -n "$recf" ] && { echo "REFUSED: --rec and --starts together"; exit 2; }
        [ -x "$I2S_BIN/i2s_duplex" ] || { echo "REFUSED: $I2S_BIN/i2s_duplex missing"; exit 2; }
    fi
    if [ -n "$loops" ]; then        # task 0092 H.2: one duplex start of L seconds, bounded: 60..3700 s, not with --starts / --rec / --drv / loopback bits
        [[ "$loops" =~ ^[0-9]+$ ]] && [ "$loops" -ge 60 ] && [ "$loops" -le 3700 ] || { echo "REFUSED: --loop 60..3700 s (got '$loops')"; exit 2; }
        [ -z "$starts" ] && [ -z "$recf" ] && [ -z "$drv" ] && [ "$rfloop" = 0 ] && [ "$digloop" = 0 ] \
            || { echo "REFUSED: --loop not with --starts, --rec, --drv, --rfloop or --digloop"; exit 2; }
        [ -n "$capdir" ] && [ -d "$capdir" ] || { echo "REFUSED: --capdir DIR (existing) needed with --loop"; exit 2; }
        [ -x "$I2S_BIN/i2s_duplex" ] || { echo "REFUSED: $I2S_BIN/i2s_duplex missing"; exit 2; }
    fi
    [ -n "$txfe1" ] && [ "$(( txfe1 ))" -ge 0 ] && [ $(( (txfe1 >> 4) & 7 )) -le 3 ] && [ "$(( txfe1 ))" -le 127 ] || { echo "REFUSED: --txfe1 '$txfe1'"; exit 2; }
    if [ -n "$txfe2" ]; then [[ "$txfe2" =~ ^(0x[0-9a-fA-F]+|[0-9]+)$ ]] && [ "$(( txfe2 ))" -ge 0 ] && [ "$(( txfe2 ))" -le 63 ] || { echo "REFUSED: --txfe2 '$txfe2' (0..63)"; exit 2; }; fi
    burst_evidence || exit 2
    [ -n "${PLAY_DEVICE:-}" ] && [ -n "${DEVICE:-}" ] || { echo "REFUSED: PLAY_DEVICE / DEVICE not set (run_burst exports them)"; exit 2; }
    local t0; t0=$(temp); mark "#temp_start $t0"
    [ "$t0" -ge "$TEMP_STOP_MC" ] 2>/dev/null && { echo "REFUSED: Pi at $t0 mC, limit $TEMP_STOP_MC"; exit 2; }
    ctl --allow-tx write TXFE1 "$txfe1"
    ctl read TXFE1; [ "$(jf 'd["registers"][0]["value"] & 0x7f')" = "$(( txfe1 ))" ] || { echo "ABORT: TXFE1 not $txfe1"; exit 1; }
    if [ -n "$txfe2" ]; then
        ctl write TXFE2 "$txfe2"
        ctl read TXFE2; [ "$(jf 'd["registers"][0]["value"] & 0x3f')" = "$(( txfe2 ))" ] || { echo "ABORT: TXFE2 not $txfe2"; exit 1; }
        mark "#txfe2 $(( txfe2 ))"
    fi
    if [ "$rfloop" = 1 ]; then
        ctl --allow-tx set CK_SEL.rf_loopback_en 1
        ctl read CK_SEL; [ $(( $(jf 'd["registers"][0]["value"]') & 0x04 )) != 0 ] || { echo "ABORT: rf_loopback_en not set"; exit 1; }
    fi
    if [ "$digloop" = 1 ]; then
        ctl --allow-tx set CK_SEL.dig_loopback_en 1
        ctl read CK_SEL; [ $(( $(jf 'd["registers"][0]["value"]') & 0x08 )) != 0 ] || { echo "ABORT: dig_loopback_en not set"; exit 1; }
    fi
    ctl --allow-tx write MODE "$mode"
    ctl read MODE; [ "$(jf 'd["registers"][0]["value"]')" = "$(( mode ))" ] || { echo "ABORT: MODE not $mode after the write"; exit 1; }
    sleep 0.2
    ctl status; local lt lr; lt=$(jf 'd["status"]["pll_lock_tx"]'); lr=$(jf 'd["status"]["pll_lock_rx"]')
    mark "#pll tx $lt rx $lr"
    [ "$lt" = 1 ] && [ "$lr" = 1 ] || { echo "ABORT: PLL not locked (tx $lt rx $lr)"; exit 1; }
    mark "#tx on $(date +%s.%N) txfe1 $txfe1 mode $mode rfloop $rfloop digloop $digloop"
    if [ -n "$loops" ]; then
        local largs=(--play-device "$PLAY_DEVICE" --cap-device "$DEVICE" --period "$PERIOD" --tail-ms 25 --slave --transmit --core 2 --fifo 80 --quiet
                     --loop-seconds "$loops" --snap-every-s 240 --xrun-continue --max-lock-mb 120)
        [ -n "${ALSA_RATE:-}" ] && largs+=(--alsa-rate "$ALSA_RATE")
        local rtw=(chrt -f 80); [ "$dother" = 1 ] && rtw=()
        taskset -c 2 "${rtw[@]}" "$I2S_BIN/i2s_duplex" --play-file "$file" --cap-file "$capdir/cap.i2sf" --summary "$capdir/cap.json" "${largs[@]}" &
        local dp=$! el=0 t prc=0 stopped=0; BG_PIDS="$dp"
        mark "#play started $(date +%s.%N) loop $loops"
        while kill -0 "$dp" 2>/dev/null; do      # the watchdog (cores 0-1): temperature every 5 s, the threads of cores 2 / 3 every 300 s
            sleep 5; el=$(( el + 5 )); t=$(temp)
            if [ "$t" -ge "$TEMP_STOP_MC" ] 2>/dev/null && [ "$stopped" = 0 ]; then mark "#temp_stop $t (limit $TEMP_STOP_MC) at $el s"; kill -TERM "$dp" 2>/dev/null; stopped=1; fi
            if [ $(( el % 60 )) = 0 ]; then mark "#loop_t $el s temp $t"; fi
            if [ $(( el % 300 )) = 0 ]; then ps -eLo psr,cls,rtprio,pcpu,comm --sort=psr 2>/dev/null | awk '($1 == 2 || $1 == 3) && $5 !~ /^(cpuhp|migration|ksoftirqd|kworker|idle_inject)/' | head -30 | sed "s/^/#loop_ps $el /" | tee -a "$MARKS"; fi
            [ "$el" -gt $(( loops + 120 )) ] && [ "$stopped" = 0 ] && { mark "#loop_overrun at $el s"; kill -TERM "$dp" 2>/dev/null; stopped=1; }
        done
        wait "$dp"; prc=$?; BG_PIDS=""
        [ "$stopped" = 1 ] && [ "$prc" = 0 ] && prc=5
        ps -eLo psr,cls,rtprio,pcpu,comm --sort=psr 2>/dev/null | awk '($1 == 2 || $1 == 3) && $5 !~ /^(cpuhp|migration|ksoftirqd|kworker|idle_inject)/' | head -30 | sed "s/^/#loop_ps end /" | tee -a "$MARKS"
        mark "#play done rc $prc"
        chip_tx_off
        local t1 th; t1=$(temp); th=$(vcgencmd get_throttled 2>/dev/null | sed 's/.*=//')
        mark "#temp_end $t1 throttled ${th:-?}"
        exit $prc
    fi
    if [ -n "$starts" ]; then
        local i k t prc=0 dargs=(--play-device "$PLAY_DEVICE" --cap-device "$DEVICE" --period "$PERIOD" --tail-ms 60 --slave --transmit --core 2 --fifo 80 --quiet)
        [ -n "${ALSA_RATE:-}" ] && dargs+=(--alsa-rate "$ALSA_RATE")
        mark "#play started"
        for (( i = 0; i < starts; i++ )); do
            k=$(printf '%03d' $(( first + i )))
            t=$(temp)
            if [ "$t" -ge "$TEMP_STOP_MC" ] 2>/dev/null; then mark "#temp_stop $t (limit $TEMP_STOP_MC) before start $k"; prc=5; break; fi
            if [ -n "$drv_on" ]; then     # task 0091 L: driver on after drv_on ms, off after drv_off ms (SPI writes from cores 0-1, time-stamped)
                ctl --allow-tx write MODE 0x07
                ( sleep "$(awk -v m="$drv_on" 'BEGIN{printf "%.3f", m / 1000}')"; mark "#drv on_req $k $(date +%s.%N)"; ctl --allow-tx write MODE 0x0F; mark "#drv on_done $k $(date +%s.%N)"
                  sleep "$(awk -v a="$drv_on" -v b="$drv_off" 'BEGIN{printf "%.3f", (b - a) / 1000}')"; mark "#drv off_req $k $(date +%s.%N)"; ctl --allow-tx write MODE 0x07; mark "#drv off_done $k $(date +%s.%N)" ) &
                BG_PIDS="$!"
            fi
            local rtw=(chrt -f 80); [ "$dother" = 1 ] && rtw=()
            taskset -c 2 "${rtw[@]}" "$I2S_BIN/i2s_duplex" --play-file "$file" --cap-file "$capdir/cap_$k.i2sf" --summary "$capdir/cap_$k.json" "${dargs[@]}"
            prc=$?
            if [ -n "$drv_on" ]; then wait $BG_PIDS 2>/dev/null; BG_PIDS=""; fi
            if [ "$xrc" = 1 ] && [ $prc = 3 ]; then    # task 0091 U: count, log the time and the threads of cores 2 / 3, go on
                mark "#xrun $k $(date +%s.%N) temp $t"
                ps -eLo psr,cls,rtprio,pcpu,comm --sort=psr 2>/dev/null | awk '$1 == 2 || $1 == 3' | head -20 | sed 's/^/#xrun_ps /'
                prc=0
            fi
            mark "#start $k rc $prc temp $t"
            [ $prc = 0 ] || break
        done
        mark "#play done rc $prc"
        chip_tx_off
        local t1 th; t1=$(temp); th=$(vcgencmd get_throttled 2>/dev/null | sed 's/.*=//')
        mark "#temp_end $t1 throttled ${th:-?}"
        exit $prc
    fi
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
run_burst() {   # run_burst FILE [extra _burst args]: hat_pa run --tx around _burst (always GPIO22 high); result in $BRC
    local f=$1; shift
    : > "$MARKS"
    export DEVICE PLAY_DEVICE
    pa --log "$OUT/pa.log" run --tx -- bash "$H88/txcal.sh" _burst "$f" "$SECS" "$@"; BRC=$?
    echo "#hat_pa_rc $BRC"
}
burst_items() {
    grep -q '^#tx on' "$MARKS" && grep -q '^#play done rc 0' "$MARKS" && [ "$BRC" = 0 ] && item burst PASS "tx on, stream played (exit 0), TX bits off again" \
        || item burst FAIL "hat_pa rc $BRC; markers: $(tr '\n' ' ' < "$MARKS" | cut -c1-300)"
    t1=$(sed -n 's/^#temp_end \([0-9]*\).*/\1/p' "$MARKS" | tail -1); th=$(sed -n 's/^#temp_end [0-9]* throttled \(.*\)/\1/p' "$MARKS" | tail -1)
    if [ -n "$t1" ] && [ "$t1" -lt "$TEMP_STOP_MC" ] && [ "${th:-0x0}" = 0x0 ]; then item thermal PASS "Pi $(sed -n 's/^#temp_start \([0-9]*\)/\1/p' "$MARKS" | head -1) -> $t1 mC, throttled $th"
    else item thermal FAIL "Pi end temperature '${t1:-}' mC (limit $TEMP_STOP_MC), throttled '${th:-}'"; fi
}
pre_state() {
    ctl read MODE; m=$(jf 'd["registers"][0]["value"]')
    [ "$m" = 3 ] && item pre_mode PASS "MODE 0x03 before the burst" || item pre_mode FAIL "MODE '$m' (run setup first)"
    [ "$m" = 3 ] || { finish "txcal_$STEP"; exit 1; }
    pa_row1 || { finish "txcal_$STEP"; exit 1; }
}

case "$STEP" in
setup)
    pa safe; prc=$?
    [ $prc = 0 ] && item pa_safe PASS "hat_pa safe" || { item pa_safe FAIL "hat_pa safe rc $prc"; finish txcal_setup; exit 1; }
    [ -z "$RX_LNA$RX_PGA" ] && RX_LNA=6 RX_PGA=0          # the safe default: the lowest RX gain
    awk -v o="$TX_OFFSET_HZ" 'BEGIN{exit !(o == 0 || (o >= 5000 && o <= 40000))}' || { item offset FAIL "--tx-offset-hz 0 or 5000..40000 (got $TX_OFFSET_HZ)"; finish txcal_setup; exit 1; }
    for p in vendor product product_id product_ver uuid; do echo "#hat $p = $(tr -d '\0' < /proc/device-tree/hat/$p 2>/dev/null)"; done
    device
    item devices INFO "capture $DEVICE, playback $PLAY_DEVICE"
    ctl reset
    ctl init-rx-b2; [ "$CTL_RC" = 0 ] && item init PASS "init-rx-b2 (TX off)" || { item init FAIL "rc $CTL_RC"; finish txcal_setup; exit 1; }
    RX_MHZ=$(awk -v f="$FREQ_MHZ" -v o="$TX_OFFSET_HZ" 'BEGIN{printf "%.6f", f - o / 1e6}')
    ctl freq --rx "$RX_MHZ" --tx "$FREQ_MHZ"
    if [ "$CTL_RC" = 0 ]; then
        wt=$(jf 'd["freq"]["tx"]["freq_rf"]'); wr=$(jf 'd["freq"]["rx"]["freq_rf"]')
        echo "#words tx $wt rx $wr delta $(( wt - wr ))"
        item freq PASS "TX LO $FREQ_MHZ MHz (word $wt), RX LO $RX_MHZ MHz (word $wr): offset $(( wt - wr )) words = $(awk -v d=$(( wt - wr )) 'BEGIN{printf "%.1f", d * 38.4e6 / 1048576}') Hz"
        printf 'FREQ_MHZ=%s\nTX_OFFSET_HZ=%s\nRX_MHZ=%s\nDELTA_WORDS=%s\n' "$FREQ_MHZ" "$TX_OFFSET_HZ" "$RX_MHZ" "$(( wt - wr ))" > "$STATE"
    else item freq FAIL "rc $CTL_RC"; finish txcal_setup; exit 1; fi
    rx_gain
    ctl write TXFE1 0x00
    ctl write MODE 0x03
    sleep 0.5
    ctl status; lr=$(jf 'd["status"]["pll_lock_rx"]')
    [ "$lr" = 1 ] && item pll_rx PASS "RX PLL locked at $RX_MHZ MHz" || item pll_rx FAIL "RX PLL lock '$lr'"
    tx_off_check
    ctl read MODE; [ "$(jf 'd["registers"][0]["value"]')" = 3 ] && item mode_03 PASS "MODE 0x03 (ref + rx) read back" || item mode_03 FAIL "MODE not 0x03"
    pa_row1
    place_vcgencmd_info end
    finish txcal_setup ;;
burst)
    need_secs 10; need_level; need_gains
    tone=(); [ "$ZEROS" = 0 ] && [ -z "$PATTERN" ] && tone=(--tone-dbfs "$DBFS")
    [ -n "$TONES" ] && tone+=(--tones "$TONES"); [ "$IQG" != 0 ] && tone+=(--iq-gain-db "$IQG")
    [ -n "$PATTERN" ] && tone+=(--pattern "$PATTERN")
    pr=(); [ -n "$PRED" ] && pr=(--pred-dbm "$PRED")
    pj=$(py "$TXCAL_PY" predict --dac-gain "$DACG" --mixer-gain "$MIXG" --i-dc "$IDC" --q-dc "$QDC" "${tone[@]}" "${pr[@]}"); prc=$?
    echo "#predict $pj"
    [ $prc = 0 ] && item predict PASS "$pj" || { item predict FAIL "refused: $pj"; finish txcal_burst; exit 2; }
    device
    pre_state
    tx_off_check
    rx_gain
    f=$OUT/txcal_stream.i2s; rm -f "$f" "$OUT/txcal_cap.i2s"
    if [ -n "$PATTERN" ]; then py "$H88/txcal_stream.py" --pattern "$PATTERN" --seconds "$SECS" --out "$f" || { item stream FAIL "txcal_stream.py refused"; finish txcal_burst; exit 2; }
    elif [ "$ZEROS" = 1 ]; then py "$H88/txcal_stream.py" --i-dc "$IDC" --q-dc "$QDC" --zeros --seconds "$SECS" --out "$f" || { item stream FAIL "txcal_stream.py refused"; finish txcal_burst; exit 2; }
    else
        tsel=(--tone-hz "$TONE_HZ"); [ -n "$TONES" ] && tsel=(--tones "$TONES")
        py "$H88/txcal_stream.py" --i-dc "$IDC" --q-dc "$QDC" --dbfs "$DBFS" "${tsel[@]}" --iq-gain-db "$IQG" --iq-phase-deg "$IQP" --seconds "$SECS" --out "$f" \
            || { item stream FAIL "txcal_stream.py refused"; finish txcal_burst; exit 2; }
    fi
    extra=(--txfe1 "$TXFE1V" --mode "$MODEV"); [ "$SWAP" = 1 ] && extra+=(--swap-slots); [ "$RFLOOP" = 1 ] && extra+=(--rfloop)
    [ -n "$TXFE2V" ] && extra+=(--txfe2 "$TXFE2V")
    [ "$REC" = 1 ] && extra+=(--rec "$OUT/txcal_cap.i2s")
    run_burst "$f" "${extra[@]}"
    burst_items
    if [ "$REC" = 1 ]; then
        tm=""; if [ "$ZEROS" = 0 ] && [ -z "$PATTERN" ]; then tm=${TONES%%,*}; tm=${tm:-$TONE_HZ}; fi
        if [ -s "$OUT/txcal_cap.i2s" ]; then loop_metrics "$OUT/txcal_cap.i2s" "$tm"; else item capture FAIL "no capture file"; fi
        rm -f "$OUT/txcal_cap.i2s"
    fi
    rm -f "$f"
    tx_off_check
    pa_row1
    place_vcgencmd_info end
    finish txcal_burst ;;
delay)
    # task 0089 C.1: HAT group 5. The stream, the limit (the PC's prediction or the model: the marker / tone peak like a tone), N starts in batches
    [[ "$STARTS" =~ ^[0-9]+$ ]] && [ "$STARTS" -ge 1 ] && [ "$STARTS" -le 400 ] || { echo "--starts 1..400 (got '$STARTS')"; exit 2; }
    [[ "$BATCH" =~ ^[0-9]+$ ]] && [ "$BATCH" -ge 1 ] && [ "$BATCH" -le 40 ] || { echo "--batch 1..40 (got '$BATCH')"; exit 2; }
    [[ "$KEEP" =~ ^[0-9]+$ ]] || { echo "--keep K (got '$KEEP')"; exit 2; }
    [ "$RFLOOP" = 1 ] && [ "$DIGLOOP" = 1 ] && { echo "--rfloop and --digloop together"; exit 2; }
    [ "$DIGLOOP" = 1 ] && [ "$MODEB" = tx-driver ] && MODEB=rx-only          # the digital loop needs no TX analogue: MODE 0x03 unless asked
    DBFS=${DBFS:--12}
    need_gains
    G5=$H88/g5_delay.py
    f=$OUT/g5_stream.i2sf; rm -f "$f"
    sj=$(py "$G5" stream --out "$f" --dbfs "$DBFS" --tone-hz "$TONE_HZ"); src=$?
    echo "$sj"
    [ $src = 0 ] && item stream PASS "$(printf '%s' "$sj" | cut -c1-300)" || { item stream FAIL "g5_delay.py stream refused: $sj"; finish txcal_delay; exit 2; }
    SECS=$(printf '%s' "$sj" | sed -n 's/^#g5_stream //p' | py -c 'import sys, json; print("%.4f" % json.load(sys.stdin)["seconds"])')
    pr=(); [ -n "$PRED" ] && pr=(--pred-dbm "$PRED")
    pj=$(py "$TXCAL_PY" predict --dac-gain "$DACG" --mixer-gain "$MIXG" --tone-dbfs "$DBFS" "${pr[@]}"); prc=$?
    echo "#predict $pj"
    [ $prc = 0 ] && item predict PASS "$pj" || { item predict FAIL "refused: $pj"; finish txcal_delay; exit 2; }
    device
    pre_state
    tx_off_check
    rx_gain
    CAPDIR=$OUT/g5cap; rm -rf "$CAPDIR"; mkdir -p "$CAPDIR"
    extra=(--txfe1 "$TXFE1V" --mode "$MODEV"); [ "$RFLOOP" = 1 ] && extra+=(--rfloop); [ "$DIGLOOP" = 1 ] && extra+=(--digloop)
    done_n=0; batch_rc=0
    while [ "$done_n" -lt "$STARTS" ]; do
        n=$(( STARTS - done_n )); [ "$n" -gt "$BATCH" ] && n=$BATCH
        t=$(temp); if [ "$t" -ge "$TEMP_STOP_MC" ] 2>/dev/null; then item thermal FAIL "Pi at $t mC before batch $done_n (limit $TEMP_STOP_MC)"; break; fi
        echo "#batch first $done_n n $n temp $t"
        run_burst "$f" "${extra[@]}" --starts "$n" --capdir "$CAPDIR" --first "$done_n"
        burst_items
        ok_n=$(grep -c '^#start [0-9]* rc 0 ' "$MARKS")
        py "$G5" analyse --stream "$f" --state "$STATE" --dir "$CAPDIR" --first "$done_n" --n "$ok_n" --tone-hz "$TONE_HZ" --keep "$KEEP"
        done_n=$(( done_n + ok_n ))
        [ "$BRC" = 0 ] && [ "$ok_n" = "$n" ] || { batch_rc=1; item starts FAIL "batch stopped after $ok_n of $n starts (hat_pa rc $BRC)"; break; }
    done
    [ "$batch_rc" = 0 ] && item starts PASS "$done_n linked starts, each played and captured (analysis: the #g5 lines)"
    echo "#delay_done starts $done_n"
    rm -f "$f"
    tx_off_check
    pa_row1
    place_vcgencmd_info end
    finish txcal_delay ;;
play)
    # task 0090 (group 6 H1 / H2): a stream file built on the PC, one i2s_play burst or N linked duplex starts with the captures kept
    [ -n "$PLAYFILE" ] && [ -s "$PLAYFILE" ] || { echo "--file F (an existing stream file) needed"; exit 2; }
    need_gains
    if [ "$FSU_CABLING" = 1 ] || [ -n "$J2LIM" ]; then
        [ "$FSU_CABLING" = 1 ] && [ -n "$J2LIM" ] || { echo "--fsu-cabling and --j2-limit-dbm only together"; exit 2; }
        [ "$STARTS_SET" = 1 ] && { echo "REFUSED: --fsu-cabling with --starts (the duplex starts read J1: its -30 dBm limit stands)"; exit 2; }
    fi
    sj=$(py "$H88/txcal_stream.py" --check "$PLAYFILE"); src=$?
    echo "#play_file $sj"
    [ $src = 0 ] && item stream PASS "$sj" || { item stream FAIL "txcal_stream.py --check refused the file"; finish txcal_play; exit 2; }
    SECS=$(printf '%s' "$sj" | py -c 'import sys, json; print("%.4f" % json.load(sys.stdin)["seconds"])')
    ENV=$(printf '%s' "$sj" | py -c 'import sys, json; print("%.3f" % json.load(sys.stdin)["env_peak_dbfs"])')
    pr=(); [ -n "$PRED" ] && pr=(--pred-dbm "$PRED")
    [ "$FSU_CABLING" = 1 ] && pr+=(--fsu-cabling --j2-limit-dbm "$J2LIM")
    pj=$(py "$TXCAL_PY" predict --dac-gain "$DACG" --mixer-gain "$MIXG" --tone-dbfs "$ENV" "${pr[@]}"); prc=$?
    echo "#predict $pj"
    [ $prc = 0 ] && item predict PASS "$pj" || { item predict FAIL "refused: $pj"; finish txcal_play; exit 2; }
    device
    pre_state
    tx_off_check
    rx_gain
    extra=(--txfe1 "$TXFE1V" --mode "$MODEV"); [ "$RFLOOP" = 1 ] && extra+=(--rfloop)
    if [ -n "$DRV" ]; then       # task 0091 L: driver settle time (driver off -> on -> off inside every start, written by _burst)
        [ "$STARTS_SET" = 1 ] && [ "$MODEV" = 0x07 ] || { echo "--driver-toggle ON_MS,OFF_MS only with --starts and --mode-bits tx-only"; exit 2; }
        extra+=(--drv "$DRV")
    fi
    if [ "$XRC" = 1 ]; then       # task 0091 U: an xrun (i2s_duplex exit 3) is counted and logged, the batch goes on
        [ "$STARTS_SET" = 1 ] || { echo "--xrun-continue only with --starts"; exit 2; }
        extra+=(--xrun-continue)
    fi
    if [ "$DOTHER" = 1 ]; then    # task 0091 U: i2s_duplex started at SCHED_OTHER (its own --fifo 80 after mlockall), not under chrt -f 80
        [ "$STARTS_SET" = 1 ] || { echo "--duplex-other only with --starts"; exit 2; }
        extra+=(--duplex-other)
    fi
    if [ -n "$LOOPSECS" ]; then   # task 0092 H.2: one continuous duplex start (xruns recovered and counted inside i2s_duplex)
        [ "$STARTS_SET" = 0 ] && [ "$FSU_CABLING" = 0 ] && [ -z "$DRV" ] && [ "$XRC" = 0 ] && [ "$RFLOOP" = 0 ] \
            || { echo "--loop-seconds not with --starts, --fsu-cabling, --driver-toggle, --xrun-continue (implied) or --rfloop"; exit 2; }
        [[ "$LOOPSECS" =~ ^[0-9]+$ ]] && [ "$LOOPSECS" -ge 60 ] && [ "$LOOPSECS" -le 3700 ] || { echo "--loop-seconds 60..3700 (got '$LOOPSECS')"; exit 2; }
        CAPDIR=$OUT/playcap; rm -rf "$CAPDIR"; mkdir -p "$CAPDIR"
        t=$(temp); echo "#loopstart temp $t seconds $LOOPSECS"
        run_burst "$PLAYFILE" "${extra[@]}" --loop "$LOOPSECS" --capdir "$CAPDIR"
        burst_items
        if [ -s "$CAPDIR/cap.json" ]; then
            lj=$(py -c 'import sys, json; d = json.loads(open(sys.argv[1]).read().strip().splitlines()[-1]); print(json.dumps({k: d.get(k) for k in ("exit", "wall_s", "cycles", "mlock", "fifo_ok", "memory_mb", "xruns_capture", "xruns_playback", "xrun_events_dropped")} | {"xrun_events": d.get("xrun_events"), "snapshots": len(d.get("snapshots") or [])}))' "$CAPDIR/cap.json")
            echo "#loop_summary $lj"
            item loop PASS "$lj"
        else item loop FAIL "no summary $CAPDIR/cap.json"; fi
        echo "#play_done loop $LOOPSECS capdir $CAPDIR"
    elif [ "$STARTS_SET" = 1 ]; then
        [[ "$STARTS" =~ ^[0-9]+$ ]] && [ "$STARTS" -ge 1 ] && [ "$STARTS" -le 400 ] || { echo "--starts 1..400 (got '$STARTS')"; exit 2; }
        [[ "$BATCH" =~ ^[0-9]+$ ]] && [ "$BATCH" -ge 1 ] && [ "$BATCH" -le 40 ] || { echo "--batch 1..40 (got '$BATCH')"; exit 2; }
        CAPDIR=$OUT/playcap; rm -rf "$CAPDIR"; mkdir -p "$CAPDIR"
        done_n=0; batch_rc=0
        while [ "$done_n" -lt "$STARTS" ]; do
            n=$(( STARTS - done_n )); [ "$n" -gt "$BATCH" ] && n=$BATCH
            t=$(temp); if [ "$t" -ge "$TEMP_STOP_MC" ] 2>/dev/null; then item thermal FAIL "Pi at $t mC before batch $done_n (limit $TEMP_STOP_MC)"; batch_rc=1; break; fi
            echo "#batch first $done_n n $n temp $t"
            run_burst "$PLAYFILE" "${extra[@]}" --starts "$n" --capdir "$CAPDIR" --first "$done_n"
            burst_items
            ok_n=$(grep -c '^#start [0-9]* rc 0 ' "$MARKS")
            done_n=$(( done_n + ok_n ))
            [ "$BRC" = 0 ] && [ "$ok_n" = "$n" ] || { batch_rc=1; item starts FAIL "batch stopped after $ok_n of $n starts (hat_pa rc $BRC)"; break; }
        done
        [ "$batch_rc" = 0 ] && item starts PASS "$done_n linked starts, captures in $CAPDIR"
        echo "#play_done starts $done_n capdir $CAPDIR"
    else
        run_burst "$PLAYFILE" "${extra[@]}"
        burst_items
        echo "#play_done starts 0"
    fi
    tx_off_check
    pa_row1
    place_vcgencmd_info end
    finish txcal_play ;;
rxfloor)
    need_secs 10
    device
    pre_state
    rx_gain
    rm -f "$OUT/txcal_cap.i2s"
    : > "$MARKS"; mark "#temp_start $(temp)"
    if [ "$SUPPLY" = 1 ]; then pa --log "$OUT/pa.log" run --tx -- taskset -c 3 chrt -f 80 "$I2S_BIN/i2s_rec" --device "$DEVICE" --rate "$RATE" --seconds "$SECS" \
            --period "$PERIOD" --slave --quiet --out "$OUT/txcal_cap.i2s" ${ALSA_RATE:+--alsa-rate "$ALSA_RATE"}; BRC=$?
    else rec3 "$OUT/txcal_cap.i2s" "$SECS"; BRC=$?; fi
    mark "#temp_end $(temp) throttled $(vcgencmd get_throttled 2>/dev/null | sed 's/.*=//')"
    [ "$BRC" = 0 ] && item capture PASS "RX capture $SECS s, chip TX bits 0, GPIO22 $( [ "$SUPPLY" = 1 ] && echo high || echo low )" || item capture FAIL "rc $BRC"
    [ -s "$OUT/txcal_cap.i2s" ] && loop_metrics "$OUT/txcal_cap.i2s"
    if [ -n "$SAVE" ] && [ -s "$OUT/txcal_cap.i2s" ]; then      # task 0091 L: keep the capture for the PC (playcap/, wiped by the next play)
        [[ "$SAVE" =~ ^[A-Za-z0-9_]+$ ]] || { echo "--save NAME: letters, digits, _ only"; exit 2; }
        mkdir -p "$OUT/playcap"; mv "$OUT/txcal_cap.i2s" "$OUT/playcap/$SAVE.i2sf"; echo "#saved $OUT/playcap/$SAVE.i2sf"
    fi
    rm -f "$OUT/txcal_cap.i2s"
    tx_off_check
    pa_row1
    place_vcgencmd_info end
    finish txcal_rxfloor ;;
end)
    FINAL_MODE=0x01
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
    finish txcal_end ;;
_burst) burst "$@" ;;
*) echo "usage: txcal.sh setup [--freq-mhz F] [--tx-offset-hz 0|20000] | burst ... --seconds S | delay [--rfloop|--digloop] ... | play --file F ... | rxfloor --seconds S [--supply] | end"; exit 2 ;;
esac
