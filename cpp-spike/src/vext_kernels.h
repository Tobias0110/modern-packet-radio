// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Throwaway spike (task 0062 item 4b): the same two kernels written ONCE with GCC vector extensions
// (no intrinsics, no #ifdef): Viterbi K=7 int16 add-compare-select (8 states per vector) and complex FIR.
// Built unchanged for ARM NEON (Cortex-A7) and x86-64 (SSE2 baseline, optionally -mavx2). Little endian assumed.
#pragma once
#include "kernels.h"

namespace vx {

typedef int16_t v8i16 __attribute__((vector_size(16)));
typedef uint16_t v8u16 __attribute__((vector_size(16)));
typedef int8_t v16i8 __attribute__((vector_size(16)));
typedef float v4f __attribute__((vector_size(16)));
typedef int32_t v4i __attribute__((vector_size(16)));

// saturating int16 add by compare-and-select (overflow iff the sign of the sum differs from both operands)
inline v8i16 sat_add(v8i16 a, v8i16 b) {
    v8i16 s = (v8i16)((v8u16)a + (v8u16)b);
    v8i16 ovf = ((a ^ s) & (b ^ s)) < 0;           // -1 where overflow
    v8i16 lim = (a >> 15) ^ (v8i16){0x7FFF, 0x7FFF, 0x7FFF, 0x7FFF, 0x7FFF, 0x7FFF, 0x7FFF, 0x7FFF};
    return (ovf & lim) | (~ovf & s);
}
inline v8i16 wrap_add(v8i16 a, v8i16 b) { return (v8i16)((v8u16)a + (v8u16)b); }
inline v8i16 even16(v8i16 a, v8i16 b) { return __builtin_shuffle(a, b, (v8i16){0, 2, 4, 6, 8, 10, 12, 14}); }
inline v8i16 odd16(v8i16 a, v8i16 b) { return __builtin_shuffle(a, b, (v8i16){1, 3, 5, 7, 9, 11, 13, 15}); }
inline v8i16 hadd(v8i16 a, v8i16 b) { return even16(a, b) + odd16(a, b); }

struct ViterbiVextTables {
    v8i16 m0[8][2], m1[8][2];  // -1 where the cost term is +l (output bit set), 0 where -l
    ViterbiVextTables(const kern::ViterbiTables& T) {
        for (int g = 0; g < 8; g++)
            for (int b = 0; b < 2; b++)
                for (int j = 0; j < 8; j++) {
                    int o = T.out[8 * g + j][b];
                    m0[g][b][j] = (o & 2) ? -1 : 0;  // -1: cost term is +l0
                    m1[g][b][j] = (o & 1) ? -1 : 0;
                }
    }
};

template <bool Sat>
inline int viterbi_i16_vext(const kern::ViterbiTables&, const ViterbiVextTables& N, const int8_t* llr, int n,
                            uint64_t* dec, uint8_t* out_bits, int16_t* pm_out = nullptr) {
    v8i16 pm[8];
    for (int g = 0; g < 8; g++)
        for (int j = 0; j < 8; j++) pm[g][j] = (g == 0 && j == 0) ? 0 : 4000;
    const v8i16 W = {1, 2, 4, 8, 16, 32, 64, 128};
    for (int t = 0; t < n; t++) {
        const int a0 = llr[2 * t], a1 = llr[2 * t + 1];
        const v8i16 l0 = {int16_t(a0), int16_t(a0), int16_t(a0), int16_t(a0), int16_t(a0), int16_t(a0), int16_t(a0), int16_t(a0)};
        const v8i16 l1 = {int16_t(a1), int16_t(a1), int16_t(a1), int16_t(a1), int16_t(a1), int16_t(a1), int16_t(a1), int16_t(a1)};
        const v8i16 nl0 = -l0, nl1 = -l1, d0 = l0 ^ nl0, d1 = l1 ^ nl1;
        v8i16 nn[8], pk[8];
        for (int h = 0; h < 4; h++) {  // predecessors 16h..16h+15: even = branch 0, odd = branch 1
            const v8i16 p0 = even16(pm[2 * h], pm[2 * h + 1]), p1 = odd16(pm[2 * h], pm[2 * h + 1]);
            for (int g = h; g < 8; g += 4) {
                const v8i16 c0 = (nl0 ^ (N.m0[g][0] & d0)) + (nl1 ^ (N.m1[g][0] & d1));
                const v8i16 c1 = (nl0 ^ (N.m0[g][1] & d0)) + (nl1 ^ (N.m1[g][1] & d1));
                const v8i16 a = Sat ? sat_add(p0, c0) : wrap_add(p0, c0);
                const v8i16 b = Sat ? sat_add(p1, c1) : wrap_add(p1, c1);
                const v8i16 pick = b < a;  // -1 / 0, tie takes a
                nn[g] = (pick & b) | (~pick & a);
                pk[g] = pick & W;
            }
        }
        // decision bits without movemask: lane g of the last hadd = the 8 bits of group g
        const v8i16 x0 = hadd(pk[0], pk[1]), x1 = hadd(pk[2], pk[3]), x2 = hadd(pk[4], pk[5]), x3 = hadd(pk[6], pk[7]);
        const v8i16 r = hadd(hadd(x0, x1), hadd(x2, x3));
        const v16i8 bytes = __builtin_shuffle((v16i8)r, (v16i8)r, (v16i8){0, 2, 4, 6, 8, 10, 12, 14, 0, 0, 0, 0, 0, 0, 0, 0});
        std::memcpy(&dec[t], &bytes, 8);
        const int16_t m = nn[0][0];
        const v8i16 mv = {m, m, m, m, m, m, m, m};
        for (int g = 0; g < 8; g++) pm[g] = wrap_add(nn[g], -mv);
    }
    int16_t fin[kern::VS];
    std::memcpy(fin, pm, sizeof fin);
    if (pm_out) std::memcpy(pm_out, fin, sizeof fin);
    int best = 0;
    for (int s = 1; s < kern::VS; s++)
        if (fin[s] < fin[best]) best = s;
    int ns = best;
    for (int t = n - 1; t >= 0; t--) {
        out_bits[t] = uint8_t(ns >> 5);
        ns = ((ns & 31) << 1) | int((dec[t] >> ns) & 1);
    }
    return best;
}

// complex FIR, complex taps, interleaved complex float input; n multiple of 4, x has n + ntaps + 3 entries.
// P = sum hr*x, Q = sum hi*x per pair of outputs; out = P + (-Q1, Q0).
inline void fir_cplx_vext(const kern::cf* x, kern::cf* y, int n, const kern::cf* h, int ntaps) {
    v4f HR[128], HI[128];
    for (int k = 0; k < ntaps; k++) {
        HR[k] = (v4f){h[k].re, h[k].re, h[k].re, h[k].re};
        HI[k] = (v4f){h[k].im, h[k].im, h[k].im, h[k].im};
    }
    const v4f sgn = {-1, 1, -1, 1};
    for (int i = 0; i < n; i += 4) {
        v4f P0 = {0, 0, 0, 0}, Q0 = P0, P1 = P0, Q1 = P0;
        for (int k = 0; k < ntaps; k++) {
            v4f a, b;
            std::memcpy(&a, x + i + k, 16);
            std::memcpy(&b, x + i + k + 2, 16);
            P0 += HR[k] * a; Q0 += HI[k] * a;
            P1 += HR[k] * b; Q1 += HI[k] * b;
        }
        const v4f o0 = P0 + __builtin_shuffle(Q0, (v4i){1, 0, 3, 2}) * sgn;
        const v4f o1 = P1 + __builtin_shuffle(Q1, (v4i){1, 0, 3, 2}) * sgn;
        std::memcpy(y + i, &o0, 16);
        std::memcpy(y + i + 2, &o1, 16);
    }
}

}  // namespace vx
