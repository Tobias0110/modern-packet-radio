// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Task 0068 item 1(c): NEON variants of the K=7 int16 Viterbi step, written as COPIES next to the shipped spike kernel
// (cpp-spike/src/kernels.h stays unchanged and is included as the scalar reference and as the "saturating, normalised every step"
// variant S). Spike convention (minimising metric, cost -l0-l1 ...), which is the mirror of sim/viterbi_int.py (maximising).
//   S    spike viterbi_i16_neon: vqaddq_s16, vcltq_s16, normalise every step (subtract the metric of state 0, scalar reload)
//   W1   wrapping, metrics in memory like the spike: vaddq_s16, compare by difference (vsubq + vshrq_n_s16 15), no normalisation
//   W2   wrapping, the 64 metrics stay in 8 q registers (vuzpq_s16 for even / odd predecessors), no normalisation
//   N16  as W1 with plain compare vcltq_s16 and normalisation (subtract the metric of state 0) every 16 steps
//   NM16 as N16 but subtract the minimum (vminq tree) instead of state 0
// Functional check (qemu-arm or the board): all variants give the same decisions and bits as the scalar viterbi_i16 on the same input.
// Build: docker run --rm -v "$PWD:/work" -u "$(id -u):$(id -g)" nanopi-spike-cross arm-linux-gnueabihf-g++ -std=c++17 -O3 -mcpu=cortex-a7
//        -mfpu=neon-vfpv4 -mfloat-abi=hard -static -Icpp-spike/src analysis/viterbi_wrap_0068_neon.cpp -o /tmp/vw_neon
#include <arm_neon.h>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include "kernels.h"
using namespace kern;

static inline uint64_t pack_decisions(uint16x8_t pick[8]) {
    static const uint8_t wbits[8] = {1, 2, 4, 8, 16, 32, 64, 128};
    const uint8x8_t W = vld1_u8(wbits);
    uint64_t d = 0;
    for (int g = 0; g < 8; g++) {
        uint8x8_t pb = vand_u8(vmovn_u16(pick[g]), W);
        pb = vpadd_u8(pb, pb); pb = vpadd_u8(pb, pb); pb = vpadd_u8(pb, pb);
        d |= uint64_t(vget_lane_u8(pb, 0)) << (8 * g);
    }
    return d;
}

static int finish(const int16_t* pm, uint64_t* dec, int n, uint8_t* out_bits, bool diff_compare) {
    int best = 0;
    for (int s = 1; s < VS; s++) {
        bool better = diff_compare ? (int16_t)(uint16_t(pm[s]) - uint16_t(pm[best])) < 0 : pm[s] < pm[best];
        if (better) best = s;
    }
    int ns = best;
    for (int t = n - 1; t >= 0; t--) { out_bits[t] = uint8_t(ns >> 5); ns = ((ns & 31) << 1) | int((dec[t] >> ns) & 1); }
    return best;
}

// MODE 0 W1, 1 N (period NP, reference state 0), 2 NM (period NP, minimum)
template <int MODE, int NP>
__attribute__((noinline)) static int viterbi_mem(const ViterbiNeonTables& N, const int8_t* llr, int n, uint64_t* dec, uint8_t* out_bits) {
    alignas(16) int16_t pm[2][VS];
    for (int s = 0; s < VS; s++) pm[0][s] = (s == 0) ? 0 : 4000;
    uint16x8_t M0[8][2], M1[8][2];
    for (int g = 0; g < 8; g++) for (int b = 0; b < 2; b++) { M0[g][b] = vld1q_u16(N.m0[g][b]); M1[g][b] = vld1q_u16(N.m1[g][b]); }
    int cur = 0;
    for (int t = 0; t < n; t++) {
        const int16x8_t l0 = vdupq_n_s16(int16_t(llr[2 * t])), nl0 = vnegq_s16(l0);
        const int16x8_t l1 = vdupq_n_s16(int16_t(llr[2 * t + 1])), nl1 = vnegq_s16(l1);
        const int16_t* o = pm[cur]; int16_t* nn = pm[cur ^ 1];
        uint16x8_t pick[8];
        for (int h = 0; h < 4; h++) {
            int16x8x2_t p = vld2q_s16(o + 16 * h);
            for (int g = h; g < 8; g += 4) {
                int16x8_t c0 = vaddq_s16(vbslq_s16(M0[g][0], l0, nl0), vbslq_s16(M1[g][0], l1, nl1));
                int16x8_t c1 = vaddq_s16(vbslq_s16(M0[g][1], l0, nl0), vbslq_s16(M1[g][1], l1, nl1));
                int16x8_t a = vaddq_s16(p.val[0], c0), b = vaddq_s16(p.val[1], c1);
                if (MODE == 0) pick[g] = vreinterpretq_u16_s16(vshrq_n_s16(vsubq_s16(b, a), 15));   // b - a < 0 (signed difference)
                else pick[g] = vcltq_s16(b, a);
                vst1q_s16(nn + 8 * g, vbslq_s16(pick[g], b, a));
            }
        }
        dec[t] = pack_decisions(pick);
        cur ^= 1;
        if (MODE == 1 && (t + 1) % NP == 0) {
            const int16x8_t m = vdupq_n_s16(pm[cur][0]);
            for (int k = 0; k < VS; k += 8) vst1q_s16(pm[cur] + k, vsubq_s16(vld1q_s16(pm[cur] + k), m));
        } else if (MODE == 2 && (t + 1) % NP == 0) {
            int16x8_t v[8]; for (int k = 0; k < 8; k++) v[k] = vld1q_s16(pm[cur] + 8 * k);
            int16x8_t m = vminq_s16(vminq_s16(vminq_s16(v[0], v[1]), vminq_s16(v[2], v[3])), vminq_s16(vminq_s16(v[4], v[5]), vminq_s16(v[6], v[7])));
            int16x4_t m4 = vpmin_s16(vget_low_s16(m), vget_high_s16(m)); m4 = vpmin_s16(m4, m4); m4 = vpmin_s16(m4, m4);
            const int16x8_t mv = vdupq_lane_s16(m4, 0);
            for (int k = 0; k < 8; k++) vst1q_s16(pm[cur] + 8 * k, vsubq_s16(v[k], mv));
        }
    }
    return finish(pm[cur], dec, n, out_bits, MODE == 0);
}

// W2: metrics in registers, no normalisation, wrapping, compare by signed difference
__attribute__((noinline)) static int viterbi_reg_wrap(const ViterbiNeonTables& N, const int8_t* llr, int n, uint64_t* dec, uint8_t* out_bits) {
    int16x8_t pm[8];
    alignas(16) int16_t init[VS];
    for (int s = 0; s < VS; s++) init[s] = (s == 0) ? 0 : 4000;
    for (int g = 0; g < 8; g++) pm[g] = vld1q_s16(init + 8 * g);
    uint16x8_t M0[8][2], M1[8][2];
    for (int g = 0; g < 8; g++) for (int b = 0; b < 2; b++) { M0[g][b] = vld1q_u16(N.m0[g][b]); M1[g][b] = vld1q_u16(N.m1[g][b]); }
    for (int t = 0; t < n; t++) {
        const int16x8_t l0 = vdupq_n_s16(int16_t(llr[2 * t])), nl0 = vnegq_s16(l0);
        const int16x8_t l1 = vdupq_n_s16(int16_t(llr[2 * t + 1])), nl1 = vnegq_s16(l1);
        int16x8_t nn[8]; uint16x8_t pick[8];
        for (int h = 0; h < 4; h++) {
            int16x8x2_t p = vuzpq_s16(pm[2 * h], pm[2 * h + 1]);   // even / odd predecessors of pairs 2h, 2h+1
            for (int g = h; g < 8; g += 4) {
                int16x8_t c0 = vaddq_s16(vbslq_s16(M0[g][0], l0, nl0), vbslq_s16(M1[g][0], l1, nl1));
                int16x8_t c1 = vaddq_s16(vbslq_s16(M0[g][1], l0, nl0), vbslq_s16(M1[g][1], l1, nl1));
                int16x8_t a = vaddq_s16(p.val[0], c0), b = vaddq_s16(p.val[1], c1);
                pick[g] = vreinterpretq_u16_s16(vshrq_n_s16(vsubq_s16(b, a), 15));
                nn[g] = vbslq_s16(pick[g], b, a);
            }
        }
        dec[t] = pack_decisions(pick);
        for (int g = 0; g < 8; g++) pm[g] = nn[g];
    }
    alignas(16) int16_t fin[VS];
    for (int g = 0; g < 8; g++) vst1q_s16(fin + 8 * g, pm[g]);
    return finish(fin, dec, n, out_bits, true);
}

__attribute__((noinline)) static int viterbi_spike(const ViterbiTables& T, const ViterbiNeonTables& N, const int8_t* llr, int n, uint64_t* dec, uint8_t* out_bits) {
    return viterbi_i16_neon(T, N, llr, n, dec, out_bits);
}

int main() {
    ViterbiTables T; ViterbiNeonTables N(T);
    const int K = 4000, n = K + 6;
    static int8_t llr[2 * (K + 6)];
    static uint64_t d_ref[K + 6], d_x[K + 6]; static uint8_t b_ref[K + 6], b_x[K + 6];
    uint64_t seed = 12345;
    auto rnd = [&]() { seed = seed * 6364136223846793005ULL + 1442695040888963407ULL; return (unsigned)(seed >> 33); };
    int bad[5] = {0, 0, 0, 0, 0}, total = 0;
    for (int w = 0; w < 200; w++) {
        for (int i = 0; i < 2 * n; i++) {
            int kind = w % 5;
            llr[i] = kind == 0 ? (int8_t)((rnd() & 1) ? 127 : -127) : kind == 1 ? (int8_t)((i & 1) ? -127 : 127)
                   : kind == 2 ? (int8_t)((int)(rnd() % 255) - 127) : kind == 3 ? (int8_t)(((rnd() % 3) == 0) ? 0 : ((rnd() & 1) ? 127 : -127)) : (int8_t)(w < 100 ? 0 : -128);
            if (kind == 4) llr[i] = (int8_t)(((rnd() & 3) == 0) ? 0 : llr[i]);
        }
        // scalar spike kernel as reference (min convention, normalised every step, saturation not reached)
        viterbi_i16(T, llr, n, d_ref, b_ref);
        total++;
        auto cmp = [&](int id) { if (memcmp(d_ref, d_x, sizeof(uint64_t) * n) || memcmp(b_ref, b_x, n)) bad[id]++; };
        viterbi_mem<0, 0>(N, llr, n, d_x, b_x); cmp(0);
        viterbi_reg_wrap(N, llr, n, d_x, b_x); cmp(1);
        viterbi_mem<1, 16>(N, llr, n, d_x, b_x); cmp(2);
        viterbi_mem<2, 16>(N, llr, n, d_x, b_x); cmp(3);
        viterbi_spike(T, N, llr, n, d_x, b_x); cmp(4);
    }
    printf("codewords %d; mismatches vs scalar: W1 %d, W2 %d, N16 %d, NM16 %d, S(spike neon) %d\n", total, bad[0], bad[1], bad[2], bad[3], bad[4]);
    return (bad[0] | bad[1] | bad[2] | bad[3] | bad[4]) != 0;
}
