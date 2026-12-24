#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Build the spike benchmarks (task 0035). Throwaway code, plain C++17.
#   ./build.sh native   host compiler (x86 on the PC; on the board itself ARM flags are used automatically)
#   ./build.sh cross    arm-linux-gnueabihf-g++, static binaries for the NanoPi (Cortex-A7, NEON-VFPv4, hard float)
#   ./build.sh cross-scalar  as cross, but -mfpu=vfpv4: no NEON at all (task 0063 item 1a, A1 fully scalar)
#   ./build.sh cross-a64  (task 0079 item 3b) docker image raspi-spike-cross: i2s_duplex, i2s_rec, i2s_play, jitter for the Raspberry Pi 4
#                       (aarch64, -O3 -mcpu=cortex-a72; ALSA dynamic against libasound.so.2, libstdc++/libgcc static) -> build-a64/bin/
#   ./build.sh all      native + cross (benchmarks) + native extension
#   ./build.sh ext-native  CPython extension for the local python3 (pyext/), build/ext-native/
#   ./build.sh ext-cross   CPython extension for the board; needs the board's python3-dev files in sysroot/ (README), stops with exit 3 if missing
#   ./build.sh full     all + ext-cross
# Output: build/<target>/bin/*, build/<target>/compile.txt (compile time and peak memory of every program,
# lines "#compile <name> <seconds> <max_rss_kB>"), build/<target>/disasm.txt (vectorisation check).
set -u
cd "$(dirname "$0")"
TARGET="${1:-native}"

build_one() {
    local target="$1" CXX CC OBJDUMP FLAGS
    local out="build/$target"
    mkdir -p "$out/bin" "$out/obj"
    : > "$out/compile.txt"
    local arm_flags="-mcpu=cortex-a7 -mfpu=neon-vfpv4 -mfloat-abi=hard"
    if [ "$target" = cross ]; then
        CXX=arm-linux-gnueabihf-g++; CC=arm-linux-gnueabihf-gcc; OBJDUMP=arm-linux-gnueabihf-objdump
        FLAGS="$arm_flags -static"
    elif [ "$target" = cross-scalar ]; then
        # task 0063 item 1a: fully scalar ARM build, no NEON anywhere (no hand NEON, no PFFFT NEON, no auto-vectorisation to NEON)
        CXX=arm-linux-gnueabihf-g++; CC=arm-linux-gnueabihf-gcc; OBJDUMP=arm-linux-gnueabihf-objdump
        FLAGS="-mcpu=cortex-a7 -mfpu=vfpv4 -mfloat-abi=hard -static"
    else
        CXX="${CXX:-g++}"; CC="${CC:-gcc}"; OBJDUMP=objdump
        case "$(uname -m)" in
            armv7*|armv8l) FLAGS="$arm_flags" ;;
            *) FLAGS="" ;;
        esac
    fi
    command -v "$CXX" >/dev/null || { echo "build.sh: $CXX not found" >&2; return 1; }
    echo "== $target: $($CXX --version | head -1), flags: $FLAGS"
    local COMMON="-std=c++17 -O3 -Wall -Wextra -Isrc $FLAGS"
    local TIME=""
    [ -x /usr/bin/time ] && TIME="/usr/bin/time"

    # run one compile command, record wall seconds and peak RSS
    timed() {  # timed NAME cmd...
        local name="$1"; shift
        if [ -n "$TIME" ]; then
            $TIME -f "%e %M" -o "$out/.t" "$@" || { echo "FAILED: $name" >&2; return 1; }
            read -r secs rss < "$out/.t"
        else
            local t0 t1; t0=$(date +%s.%N); "$@" || { echo "FAILED: $name" >&2; return 1; }
            t1=$(date +%s.%N); secs=$(echo "$t1 - $t0" | bc 2>/dev/null || echo 0); rss=0
        fi
        echo "#compile $name $secs $rss" >> "$out/compile.txt"
        printf '   %-16s %6s s  %8s kB\n' "$name" "$secs" "$rss"
    }

    # PFFFT (BSD-like licence), plain C
    local PF="-DHAVE_PFFFT -Ithird_party/pffft"
    # PFFFT uses NEON only with PFFFT_ENABLE_NEON (simd/pf_neon_float.h); without it the ARM build is scalar
    # (found by task 0060; owner agreed to add it, task 0061 item 2c). Only on ARM targets.
    local PFNEON=""
    case "$FLAGS" in *neon*) PFNEON="-DPFFFT_ENABLE_NEON" ;; esac
    timed pffft_c $CC -O3 $FLAGS $PFNEON -Ithird_party/pffft -c third_party/pffft/pffft.c -o "$out/obj/pffft.o" \
        -w || return 1
    timed pffft_common_c $CC -O3 $FLAGS $PFNEON -Ithird_party/pffft -c third_party/pffft/pffft_common.c -o "$out/obj/pffft_common.o" \
        -w || return 1
    local PFO="$out/obj/pffft.o $out/obj/pffft_common.o"

    timed fft       $CXX $COMMON $PF src/bench_fft.cpp $PFO -o "$out/bin/bench_fft" || return 1
    timed fir       $CXX $COMMON src/bench_fir.cpp -o "$out/bin/bench_fir" || return 1
    timed viterbi   $CXX $COMMON src/bench_viterbi.cpp -o "$out/bin/bench_viterbi" || return 1
    # vector-extension kernels (task 0062 item 4b): same source for ARM and x86; auto-vectorisation off for the comparison
    timed vext       $CXX $COMMON -DVARIANT='"O3_autovec"' src/bench_vext.cpp -o "$out/bin/bench_vext" || return 1
    timed vext_novec $CXX $COMMON -fno-tree-vectorize -DVARIANT='"O3_no_tree_vectorize"' src/bench_vext.cpp -o "$out/bin/bench_vext_novec" || return 1
    case "$FLAGS" in *-mfpu=*) ;; *)
        timed vext_avx2 $CXX $COMMON -mavx2 -DVARIANT='"O3_avx2"' src/bench_vext.cpp -o "$out/bin/bench_vext_avx2" || return 1 ;;
    esac
    timed linalg    $CXX $COMMON src/bench_linalg.cpp -o "$out/bin/bench_linalg" || return 1
    timed pipeline  $CXX $COMMON $PF src/bench_pipeline.cpp $PFO -o "$out/bin/bench_pipeline" || return 1
    timed tx        $CXX $COMMON src/bench_tx.cpp -o "$out/bin/bench_tx" || return 1
    timed concurrent $CXX $COMMON -pthread $PF src/bench_concurrent.cpp $PFO -o "$out/bin/bench_concurrent" || return 1
    timed proxyload $CXX $COMMON -pthread $PF src/proxy_load.cpp $PFO -o "$out/bin/proxy_load" || return 1
    timed spin      $CXX $COMMON src/spin.cpp -o "$out/bin/spin" || return 1
    timed jitter    $CXX $COMMON src/jitter.cpp -o "$out/bin/jitter" || return 1
    # I2S duplex loopback test (task 0063 item 2): needs alsa-lib headers (libasound2-dev; armhf: libasound2-dev:armhf in the
    # docker image, linked dynamically, no libasound.a in Debian). Without headers: selftest-only build natively, skipped for cross.
    # Debian's libasound2-dev has no libasound.a: this one program is linked dynamically against libasound.so.2 (the board
    # has libasound2t64); libstdc++ and libgcc are linked statically.
    local IFLAGS="${FLAGS//-static/}" ILIB=""
    # cpp/tools/i2s_file.h uses the module's base (Span, fatal; task 0089 A.2): the include path to cpp/src and base/check.cpp compiled in
    # (i2s_rec, i2s_play, and i2s_duplex since its file mode, task 0089 C.1)
    local MODEM_BASE="-I../cpp/src" MODEM_CHECK="../cpp/src/base/check.cpp"
    [ "$target" != native ] && ILIB="-L/usr/lib/arm-linux-gnueabihf"
    if echo '#include <alsa/asoundlib.h>
int main(){snd_pcm_t*p=0;return snd_pcm_close(p);}' | $CXX $IFLAGS -x c++ - $ILIB -lasound -o "$out/.alsa_probe" 2>/dev/null; then
        timed i2s_duplex $CXX -std=c++17 -O3 -Wall -Wextra -Isrc $MODEM_BASE $IFLAGS -pthread -static-libstdc++ -static-libgcc src/i2s_duplex.cpp $MODEM_CHECK $ILIB -lasound -o "$out/bin/i2s_duplex" || return 1
    else
        echo "   i2s_duplex: alsa headers not found (apt install libasound2-dev; armhf: libasound2-dev:armhf): ALSA part skipped"
        if [ "$target" = native ]; then
            timed i2s_duplex $CXX $COMMON $MODEM_BASE -DI2S_NO_ALSA src/i2s_duplex.cpp $MODEM_CHECK -o "$out/bin/i2s_duplex" || return 1
            echo "   i2s_duplex: built without ALSA (selftest and the file mode with file devices)"
        else
            echo "#compile i2s_duplex skipped 0" >> "$out/compile.txt"
        fi
    fi
    # stage-B file tools (task 0075 item 4): record / play of I2S frame files; ALSA optional (the same probe as i2s_duplex), file and pipe devices need none.
    if echo '#include <alsa/asoundlib.h>
int main(){snd_pcm_t*p=0;return snd_pcm_close(p);}' | $CXX $IFLAGS -x c++ - $ILIB -lasound -o "$out/.alsa_probe2" 2>/dev/null; then
        for t in i2s_rec i2s_play; do
            timed $t $CXX -std=c++17 -O2 -Wall -Wextra -Isrc $MODEM_BASE $IFLAGS -static-libstdc++ -static-libgcc src/$t.cpp $MODEM_CHECK $ILIB -lasound -o "$out/bin/$t" || return 1
        done
    else
        for t in i2s_rec i2s_play; do
            timed $t $CXX $COMMON $MODEM_BASE -DI2S_NO_ALSA src/$t.cpp $MODEM_CHECK -o "$out/bin/$t" || return 1
        done
        echo "   i2s_rec / i2s_play: built without ALSA (file and pipe devices only)"
    fi
    timed overload  $CXX $COMMON -pthread src/bench_overload.cpp -o "$out/bin/bench_overload" || return 1
    # auto-vectorisation claim: with and without -ffast-math
    timed vec_strict $CXX $COMMON -DVARIANT='"strict"' src/bench_vec.cpp -o "$out/bin/bench_vec_strict" || return 1
    timed vec_fast   $CXX $COMMON -ffast-math -DVARIANT='"fast_math"' src/bench_vec.cpp -o "$out/bin/bench_vec_fast" || return 1
    # std::complex multiply with and without -fcx-limited-range
    timed cmul_strict  $CXX $COMMON -DVARIANT='"strict"' src/bench_cmul.cpp -o "$out/bin/bench_cmul_strict" || return 1
    timed cmul_limited $CXX $COMMON -fcx-limited-range -DVARIANT='"cx_limited_range"' src/bench_cmul.cpp -o "$out/bin/bench_cmul_limited" || return 1
    # Eigen against plain kernel (same source, compile time and memory are the point)
    timed eigen_plain $CXX $COMMON src/bench_eigen.cpp -o "$out/bin/bench_eigen_plain" || return 1
    local EIGEN_INC=""
    for d in /usr/include/eigen3 /usr/local/include/eigen3 "${EIGEN_DIR:-/nonexistent}"; do
        [ -f "$d/Eigen/Dense" ] && EIGEN_INC="$d" && break
    done
    if [ -n "$EIGEN_INC" ]; then
        timed eigen_eigen $CXX $COMMON -DUSE_EIGEN -DEIGEN_RUNTIME_NO_MALLOC -isystem "$EIGEN_INC" src/bench_eigen.cpp -o "$out/bin/bench_eigen_eigen" || return 1
    else
        echo "   eigen_eigen: Eigen headers not found (apt install libeigen3-dev, or set EIGEN_DIR): skipped"
        echo "#compile eigen_eigen skipped 0" >> "$out/compile.txt"
    fi
    ./disasm_check.sh "$out/bin" "$OBJDUMP" > "$out/disasm.txt" 2>&1 || true
    cat "$out/disasm.txt"
    echo "== $target done: $out/bin"
}

build_a64_inner() {  # runs inside the docker image
    local out=build-a64; mkdir -p "$out/bin"
    local CXX=aarch64-linux-gnu-g++ F="-std=c++17 -O3 -mcpu=cortex-a72 -Wall -Wextra -Isrc"
    local L="-L/usr/lib/aarch64-linux-gnu -lasound -static-libstdc++ -static-libgcc"
    $CXX $F -pthread -I../cpp/src src/i2s_duplex.cpp ../cpp/src/base/check.cpp $L -o "$out/bin/i2s_duplex" || return 1     # i2s_file.h (task 0089 C.1)
    # cpp/tools/i2s_file.h uses the module's base (Span, fatal; task 0089 A.2): include path to cpp/src, base/check.cpp compiled in
    for t in i2s_rec i2s_play; do $CXX $F -I../cpp/src src/$t.cpp ../cpp/src/base/check.cpp $L -o "$out/bin/$t" || return 1; done
    $CXX $F -static src/jitter.cpp -o "$out/bin/jitter" || return 1
    echo "== cross-a64 done: $out/bin"
}

case "$TARGET" in
    cross-a64)
        command -v docker >/dev/null || { echo "build.sh: docker not found" >&2; exit 3; }
        exec docker run --rm -v "$PWD/..:/work" -w /work/cpp-spike -u "$(id -u):$(id -g)" raspi-spike-cross bash build.sh cross-a64-inner ;;
    cross-a64-inner) build_a64_inner ;;
    native) build_one native ;;
    cross) build_one cross ;;
    cross-scalar) build_one cross-scalar ;;
    all) build_one native && build_one cross && pyext/build_ext.sh native ;;
    ext-native) pyext/build_ext.sh native ;;
    ext-cross) pyext/build_ext.sh cross ;;
    full) build_one native && build_one cross && pyext/build_ext.sh native && pyext/build_ext.sh cross ;;
    *) echo "usage: $0 native|cross|cross-a64|all|ext-native|ext-cross|full" >&2; exit 2 ;;
esac
