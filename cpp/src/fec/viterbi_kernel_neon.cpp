// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Viterbi kernel with ARM NEON intrinsics (MODEM_SIMD=neon). Built only for ARM with NEON.
// Production form of variant W2 of analysis/viterbi_wrap_0068_neon.cpp (metrics in 8 q registers, even / odd predecessors by
// vuzpq_s16, wrapping vaddq_s16, compare by the signed difference), in the maximising convention of viterbi_acs_scalar:
// the survivor comes from P1 where (c1 - c0) as int16 is > 0 (vsubq_s16 + vcgtq_s16 against 0, identical to the scalar rule
// for every input; W2 used vshrq_n_s16(..., 15) on c1 - c0, which differs only at a difference of exactly -32768).
#include <arm_neon.h>

#include "base/span.h"
#include "fec/viterbi_kernel.h"

namespace modem {

namespace {

// 8 lanes of 0 / -1 per group -> one decision byte per group, packed into a 64-bit word (bit 8g + j = lane j of group g).
// Pairwise adds across the groups (7 vpadd_u8 for all 8 groups instead of 3 per group as in viterbi_wrap_0068_neon.cpp).
uint64_t pack_decisions(const uint16x8_t picked[8]) {
    static const uint8_t LANE_BITS[8] = {1, 2, 4, 8, 16, 32, 64, 128};
    const uint8x8_t weights = vld1_u8(LANE_BITS);
    uint8x8_t g[8];
    for (int32_t i = 0; i < 8; i++)
        g[i] = vand_u8(vmovn_u16(picked[i]), weights);
    const uint8x8_t pairs01 = vpadd_u8(g[0], g[1]);   // lanes 0-3: group 0, 4-7: group 1 (sums of lane pairs)
    const uint8x8_t pairs23 = vpadd_u8(g[2], g[3]);
    const uint8x8_t pairs45 = vpadd_u8(g[4], g[5]);
    const uint8x8_t pairs67 = vpadd_u8(g[6], g[7]);
    const uint8x8_t quads0123 = vpadd_u8(pairs01, pairs23);   // two lanes per group
    const uint8x8_t quads4567 = vpadd_u8(pairs45, pairs67);
    const uint8x8_t bytes = vpadd_u8(quads0123, quads4567);   // lane g = decision byte of group g
    return vget_lane_u64(vreinterpret_u64_u8(bytes), 0);       // little endian: lane g -> bits 8g .. 8g+7
}

}  // namespace

// viterbi_acs_scalar() with NEON: q register g holds the metrics of states 8g .. 8g+7
void viterbi_acs_neon(const ViterbiTables& tables, Span<const int8_t> soft, Span<uint64_t> decisions,
                      Span<uint16_t> final_metrics) {
    const ptrdiff_t steps = soft.size() / 2;
    MODULE_ASSERT(soft.size() == 2 * steps, "viterbi: odd number of soft values");
    MODULE_ASSERT(decisions.size() >= steps, "viterbi: decision buffer too small");
    MODULE_ASSERT(final_metrics.size() == VITERBI_STATES, "viterbi: final_metrics must hold 64 values");
    uint16x8_t negate_a[2][8];
    uint16x8_t negate_b[2][8];
    for (int32_t branch = 0; branch < 2; branch++)
        for (int32_t g = 0; g < 8; g++) {
            negate_a[branch][g] = vreinterpretq_u16_s16(vld1q_s16(&tables.negate_a[branch][8 * g]));
            negate_b[branch][g] = vreinterpretq_u16_s16(vld1q_s16(&tables.negate_b[branch][8 * g]));
        }
    int16x8_t metric[8];
    for (int32_t g = 0; g < 8; g++)
        metric[g] = vdupq_n_s16(static_cast<int16_t>(-VITERBI_START_PENALTY));
    metric[0] = vsetq_lane_s16(0, metric[0], 0);
    const int16x8_t zero = vdupq_n_s16(0);
    const int8_t* in = soft.data();
    for (ptrdiff_t t = 0; t < steps; t++) {
        const int16x8_t a = vdupq_n_s16(in[2 * t]);
        const int16x8_t b = vdupq_n_s16(in[2 * t + 1]);
        const int16x8_t minus_a = vnegq_s16(a);
        const int16x8_t minus_b = vnegq_s16(b);
        int16x8_t next[8];
        uint16x8_t picked[8];
        for (int32_t h = 0; h < 4; h++) {
            const int16x8x2_t from = vuzpq_s16(metric[2 * h], metric[2 * h + 1]);   // val[0]: P0 (even), val[1]: P1 (odd)
            for (int32_t g = h; g < 8; g += 4) {
                const int16x8_t branch0 = vaddq_s16(vbslq_s16(negate_a[0][g], minus_a, a), vbslq_s16(negate_b[0][g], minus_b, b));
                const int16x8_t branch1 = vaddq_s16(vbslq_s16(negate_a[1][g], minus_a, a), vbslq_s16(negate_b[1][g], minus_b, b));
                const int16x8_t c0 = vaddq_s16(from.val[0], branch0);   // NEON adds wrap modulo 2^16
                const int16x8_t c1 = vaddq_s16(from.val[1], branch1);
                picked[g] = vcgtq_s16(vsubq_s16(c1, c0), zero);
                next[g] = vbslq_s16(picked[g], c1, c0);
            }
        }
        decisions[t] = pack_decisions(picked);
        for (int32_t g = 0; g < 8; g++)
            metric[g] = next[g];
    }
    for (int32_t g = 0; g < 8; g++)
        vst1q_u16(final_metrics.data() + 8 * g, vreinterpretq_u16_s16(metric[g]));
}

}  // namespace modem
