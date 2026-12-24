#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Count packed vector multiply-accumulate instructions in the disassembly of dot_f32 and cfir_f32
# (auto-vectorisation claim of review item 4). Usage: disasm_check.sh BINDIR [OBJDUMP]
BIN="${1:-build/native/bin}"
OBJ="${2:-objdump}"
command -v "$OBJ" >/dev/null || { echo "#disasm unavailable no_objdump"; exit 0; }
for v in strict fast; do
    f="$BIN/bench_vec_$v"
    [ -f "$f" ] || continue
    for fn in dot_f32 cfir_f32; do
        asm=$("$OBJ" -d --no-show-raw-insn "$f" 2>/dev/null | awk -v fn="<$fn>:" '$2==fn {p=1; next} p && /^$/ {p=0} p')
        if "$OBJ" -f "$f" 2>/dev/null | grep -qi arm; then
            q=$(echo "$asm" | grep -cE '\bv(mla|fma)\.f32\s+q')
            d=$(echo "$asm" | grep -cE '\bv(mla|fma)\.f32\s+d')
            s=$(echo "$asm" | grep -cE '\bv(mla|fma)\.f32\s+s')
            echo "#disasm $v $fn arch=arm vmla_vfma_q=$q vmla_vfma_d=$d vmla_vfma_s=$s"
        else
            p=$(echo "$asm" | grep -cE '\b(v?(mul|add)ps|vfn?m(add|sub)[0-9]*ps)\b')
            sc=$(echo "$asm" | grep -cE '\b(v?(mul|add)ss|vfn?m(add|sub)[0-9]*ss)\b')
            echo "#disasm $v $fn arch=x86 packed_mul_add=$p scalar_mul_add=$sc"
        fi
    done
done
