#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Phase-0 check with the RTL-SDR (task 0016 part 2): conducted, Lime -> RF2 -> Homemade1 -> 48.5 dB -> RTL-SDR.
cd "$(dirname "$0")/../.."
D=recordings/rtl_0016
run() {  # name, tx args..., then record ppm
    local name=$1 ppm=$2; shift 2
    python3 -u -m sounder.tx --transmit --conducted --path fsu --gain 40 --duration 40 --out $D/tx_$name "$@" > $D/tx_$name.log 2>&1 &
    local P=$!
    until grep -q "transmitting" $D/tx_$name.log || ! kill -0 $P 2>/dev/null; do sleep 1; done
    sleep 2
    python3 -m analysis.record --device rtlsdr --gain-elements TUNER=38.6 --ppm $ppm --duration 30 --out $D/rec_$name 2>&1 \
        | grep -E "^RX|calibration|wrote"
    wait $P
    tail -1 $D/tx_$name.log
}
run sounder_ppm0 0
run sounder_ppm30 30
run v1_qpsk7k 0 --mode packets --frame v1 --payload-mode "QPSK 1/2" --payload-rate 7080 --payload-bytes 250 --callsign OE3TEC
run v1_16qam34 0 --mode packets --frame v1 --payload-mode "16-QAM 3/4" --payload-rate 28300 --payload-bytes 250 --callsign OE3TEC
run v1_64qam56 0 --mode packets --frame v1 --payload-mode "64-QAM 5/6" --payload-rate 28300 --payload-bytes 250 --callsign OE3TEC
python3 -c "from bench.switch import Switch; s=Switch(); print(s.state()); s.close()"
