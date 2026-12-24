#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Build the spike CPython extension (task 0054 item 5a). Called by ../build.sh ext-native / ext-cross.
#   native: local python3 (python3-config), g++ of the PC            -> build/ext-native/spikeext<suffix>.so
#   cross:  arm-linux-gnueabihf-g++ against the board's python3-dev files in SYSROOT (default cpp-spike/sysroot)
#           -> build/ext-cross/spikeext.cpython-3XX-arm-linux-gnueabihf.so ; exit code 3 and a message if the sysroot is missing
# The extension is NOT linked against libpython (as for any Debian extension module: the symbols come from the python3
# executable that imports it). libstdc++ and libgcc are linked statically, so the board's libstdc++ version does not matter.
set -u
cd "$(dirname "$0")/.."
MODE="${1:-native}"
SRC=pyext/spikeext.cpp
FLAGS="-std=c++17 -O2 -Wall -Wextra -fPIC -shared -fvisibility=hidden -Wno-missing-field-initializers"
case "$MODE" in
native)
    command -v python3-config >/dev/null || { echo "build_ext: python3-config not found (apt install python3-dev)" >&2; exit 1; }
    out=build/ext-native; mkdir -p "$out"
    suffix="$(python3-config --extension-suffix)"
    CXX="${CXX:-g++}"
    echo "== ext-native: $($CXX --version | head -1), python $(python3 --version 2>&1)"
    # shellcheck disable=SC2046
    $CXX $FLAGS $(python3-config --includes) -static-libstdc++ -static-libgcc "$SRC" -o "$out/spikeext$suffix" || exit 1
    echo "   $out/spikeext$suffix"
    python3 pyext/check.py "$out"
    ;;
cross)
    SYSROOT="${SYSROOT:-$PWD/sysroot}"
    inc=""
    for d in "$SYSROOT"/usr/include/python3.*; do [ -f "$d/Python.h" ] && inc="$d"; done
    if [ -z "$inc" ]; then
        echo "build_ext cross: STOP, sysroot missing: copy the board's python3-dev files to cpp-spike/sysroot, see cpp-spike/README.md" >&2
        echo "                 (looked for $SYSROOT/usr/include/python3.X/Python.h)" >&2
        exit 3
    fi
    ver="${inc##*/python}"              # 3.13
    tag="cpython-${ver/./}"             # cpython-313
    # Debian: python3.X/pyconfig.h includes <arm-linux-gnueabihf/python3.X/pyconfig.h>, found through -I sysroot/usr/include
    [ -f "$SYSROOT/usr/include/arm-linux-gnueabihf/python$ver/pyconfig.h" ] || { echo "build_ext cross: STOP, sysroot incomplete: $SYSROOT/usr/include/arm-linux-gnueabihf/python$ver/pyconfig.h missing (copy that folder too, see cpp-spike/README.md)" >&2; exit 3; }
    command -v arm-linux-gnueabihf-g++ >/dev/null || { echo "build_ext cross: arm-linux-gnueabihf-g++ not found (use the Docker image, see README)" >&2; exit 1; }
    out=build/ext-cross; mkdir -p "$out"
    echo "== ext-cross: $(arm-linux-gnueabihf-g++ --version | head -1), board Python headers $ver ($inc)"
    arm-linux-gnueabihf-g++ $FLAGS -mcpu=cortex-a7 -mfpu=neon-vfpv4 -mfloat-abi=hard -I"$inc" -I"$SYSROOT/usr/include" \
        -static-libstdc++ -static-libgcc "$SRC" -o "$out/spikeext.$tag-arm-linux-gnueabihf.so" || exit 1
    echo "   $out/spikeext.$tag-arm-linux-gnueabihf.so"
    echo "   Python version to match on the board: $ver (python3 --version must show $ver.x)"
    ;;
*) echo "usage: $0 native|cross" >&2; exit 2 ;;
esac
