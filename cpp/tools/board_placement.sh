# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Product configuration of board tests (task 0076 item 1; owner 2026-11-21; docs/nanopi-board-procedure.md rule 6b, docs/cpp-port/threading-model.md
# section 2b). Sourced by the run_board_*.sh scripts AFTER they set PLACE_CPU and PLACE_FIFO and BEFORE they parse their own arguments:
#   PLACE_CPU=3 PLACE_FIFO=70; . "$(dirname "$0")/board_placement.sh"
# RX core work (idle chain, decode, whole receiver): core 3, TX build: core 2 (thread layout, step 8a of image/nanopi/jitter-matrix.md: RX and TX
# SCHED_FIFO 70, the I/O thread FIFO 80 on core 2). The script re-executes itself under taskset / chrt once (PLACED=1), so every child inherits the
# placement. First argument --not-product: run without the product kernel arguments / pin (the report must then say "not product configuration").
# Without --not-product the script refuses to run when /proc/cmdline lacks isolcpus=2-3 or the pin / class could not be set.
# Boards (task 0078 item 1c): the board is detected from /proc/device-tree/model ("Raspberry Pi 4" -> raspi, everything else -> nanopi; override with
# PLACE_BOARD=raspi|nanopi). The product configuration (isolcpus=2-3, cores 2 and 3, FIFO) is the same on both; on the Pi the header also carries
# vcgencmd get_throttled / measure_temp / measure_clk arm (place_vcgencmd_info LABEL, a no-op elsewhere; the run_board_*.sh scripts call it at the end too).
# The NanoPi output is unchanged. Prints #info lines: cpu_pin, sched, cmdline_isolcpus, cmdline_irqaffinity, cpu_isolated, rt_runtime_us, product_configuration.
PLACE_NOT_PRODUCT=${PLACE_NOT_PRODUCT:-0}
if [ "${1:-}" = --not-product ]; then PLACE_NOT_PRODUCT=1; shift; fi
if [ -z "${PLACED:-}" ]; then
    if [ "$PLACE_NOT_PRODUCT" = 1 ]; then
        exec env PLACED=1 PLACE_NOT_PRODUCT=1 bash "$0" "$@"
    fi
    exec env PLACED=1 taskset -c "$PLACE_CPU" chrt -f "$PLACE_FIFO" bash "$0" "$@"
fi
if [ -z "${PLACE_BOARD:-}" ]; then
    if cat /proc/device-tree/model 2>/dev/null | tr -d '\0' | grep -q 'Raspberry Pi'; then PLACE_BOARD=raspi; else PLACE_BOARD=nanopi; fi
fi
# vcgencmd needs /dev/vcio_gencmd (group video: image/raspi/apply.sh); get_throttled bits: 0 under-voltage now, 1 arm frequency capped, 2 throttled,
# 3 soft temperature limit; 16-19 the same since boot. Not 0x0 after a timing run: the run is discarded (docs/raspi-board-procedure.md rule 6).
place_vcgencmd_info() {
    [ "$PLACE_BOARD" = raspi ] || return 0
    if command -v vcgencmd >/dev/null 2>&1 && t=$(vcgencmd get_throttled 2>&1) && case "$t" in throttled=*) true ;; *) false ;; esac; then
        echo "#info vcgencmd_throttled${1:+_$1} ${t#throttled=}"
        echo "#info vcgencmd_temp${1:+_$1} $(vcgencmd measure_temp 2>&1)"
        echo "#info vcgencmd_arm_clock${1:+_$1} $(vcgencmd measure_clk arm 2>&1)"
    else
        echo "#warning vcgencmd does not work (${t:-not installed}): klaus must be in group video (image/raspi/apply.sh); throttling is NOT checked"
    fi
}
if [ "$PLACE_BOARD" = raspi ]; then PLACE_IMAGE=image/raspi; else PLACE_IMAGE=image/nanopi; fi
place_cmdline_arg() { tr ' ' '\n' < /proc/cmdline | sed -n "s/^$1=//p" | head -1; }
place_info() {
    echo "#info cpu_pin $(taskset -cp $$ 2>/dev/null | sed 's/.*: //') (wanted $PLACE_CPU)"
    echo "#info sched $(chrt -p $$ 2>/dev/null | tr '\n' ' ') (wanted SCHED_FIFO $PLACE_FIFO)"
    echo "#info cmdline_isolcpus $(place_cmdline_arg isolcpus)"
    echo "#info cmdline_irqaffinity $(place_cmdline_arg irqaffinity)"
    echo "#info cpu_isolated $(cat /sys/devices/system/cpu/isolated 2>/dev/null)"
    echo "#info rt_runtime_us $(cat /proc/sys/kernel/sched_rt_runtime_us 2>/dev/null) per $(cat /proc/sys/kernel/sched_rt_period_us 2>/dev/null)"
}
place_info
if [ "$PLACE_BOARD" = raspi ]; then echo "#info board $(cat /proc/device-tree/model 2>/dev/null | tr -d '\0')"; place_vcgencmd_info start; fi
if [ "$PLACE_NOT_PRODUCT" = 1 ]; then
    echo "#info product_configuration no (--not-product: the report must say \"not product configuration\"; not used for a decision)"
else
    ok=1
    [ "$(place_cmdline_arg isolcpus)" = 2-3 ] || { echo "#error the board lacks the product kernel argument isolcpus=2-3 ($PLACE_IMAGE/kernel-args.txt); pass --not-product to run anyway"; ok=0; }
    [ "$(taskset -cp $$ 2>/dev/null | sed 's/.*: //')" = "$PLACE_CPU" ] || { echo "#error not pinned to core $PLACE_CPU"; ok=0; }
    chrt -p $$ 2>/dev/null | grep -q SCHED_FIFO || { echo "#error SCHED_FIFO $PLACE_FIFO could not be set (rtprio limit: $(ulimit -r)); the owner applies a limit via $PLACE_IMAGE/, or pass --not-product"; ok=0; }
    [ $ok = 1 ] || exit 3
    echo "#info product_configuration yes (core $PLACE_CPU, SCHED_FIFO $PLACE_FIFO, isolcpus 2-3)"
fi
