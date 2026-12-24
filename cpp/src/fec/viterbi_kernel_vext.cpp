// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Viterbi kernel with GCC vector extensions (the production default, MODEM_SIMD=vext): one source for ARM NEON and x86 SSE2.
// Same arithmetic as viterbi_acs_scalar, 8 next states per vector. Vectors are only reinterpreted between int16 and uint16
// (vector casts are bit casts), so the wrapping adds are unsigned and well defined.
#include <cstring>

#include "base/span.h"
#include "fec/viterbi_kernel.h"

namespace modem {

namespace {

typedef int16_t I16x8 __attribute__((vector_size(16)));
typedef uint16_t U16x8 __attribute__((vector_size(16)));

const I16x8 EVEN_LANES = {0, 2, 4, 6, 8, 10, 12, 14};
const I16x8 ODD_LANES = {1, 3, 5, 7, 9, 11, 13, 15};
const I16x8 LANE_WEIGHT = {1, 2, 4, 8, 16, 32, 64, 128};

I16x8 splat(int32_t value) {
    const int16_t v = static_cast<int16_t>(value);
    const I16x8 out = {v, v, v, v, v, v, v, v};
    return out;
}

I16x8 load(Span<const int16_t> p) {
    MODULE_ASSERT(p.size() == 8, "viterbi load: eight values");
    I16x8 v;
    memcpy(&v, p.data(), sizeof v);
    return v;
}

// mask lanes -1: take x, lanes 0: take y
I16x8 select(I16x8 mask, I16x8 x, I16x8 y) { return (mask & x) | (~mask & y); }

I16x8 wrapping_add(I16x8 x, I16x8 y) { return reinterpret_cast<I16x8>(reinterpret_cast<U16x8>(x) + reinterpret_cast<U16x8>(y)); }

I16x8 wrapping_sub(I16x8 x, I16x8 y) { return reinterpret_cast<I16x8>(reinterpret_cast<U16x8>(x) - reinterpret_cast<U16x8>(y)); }

// lanes 0-3: sums of the lane pairs of x, lanes 4-7: of y
I16x8 pair_sums(I16x8 x, I16x8 y) { return __builtin_shuffle(x, y, EVEN_LANES) + __builtin_shuffle(x, y, ODD_LANES); }

}  // namespace

// viterbi_acs_scalar() with 8 states per vector: vector g holds the metrics of states 8g .. 8g+7
void viterbi_acs_vext(const ViterbiTables& tables, Span<const int8_t> soft, Span<uint64_t> decisions,
                      Span<uint16_t> final_metrics) {
    const ptrdiff_t steps = soft.size() / 2;
    MODULE_ASSERT(soft.size() == 2 * steps, "viterbi: odd number of soft values");
    MODULE_ASSERT(decisions.size() >= steps, "viterbi: decision buffer too small");
    MODULE_ASSERT(final_metrics.size() == VITERBI_STATES, "viterbi: final_metrics must hold 64 values");
    I16x8 negate_a[2][8];
    I16x8 negate_b[2][8];
    for (int32_t branch = 0; branch < 2; branch++)
        for (int32_t g = 0; g < 8; g++) {
            negate_a[branch][g] = load(Span<const int16_t>(tables.negate_a[branch], VITERBI_STATES).slice(8 * g, 8));
            negate_b[branch][g] = load(Span<const int16_t>(tables.negate_b[branch], VITERBI_STATES).slice(8 * g, 8));
        }
    I16x8 metric[8];
    for (int32_t g = 0; g < 8; g++)
        metric[g] = splat(-VITERBI_START_PENALTY);
    metric[0][0] = 0;
    const int8_t* in = soft.data();
    for (ptrdiff_t t = 0; t < steps; t++) {
        const I16x8 a = splat(in[2 * t]);
        const I16x8 b = splat(in[2 * t + 1]);
        const I16x8 minus_a = -a;
        const I16x8 minus_b = -b;
        I16x8 next[8];
        I16x8 picked[8];
        for (int32_t h = 0; h < 4; h++) {
            // predecessors of next states 8h .. 8h+7 and 32+8h .. 32+8h+7 are the states 16h .. 16h+15
            const I16x8 from_p0 = __builtin_shuffle(metric[2 * h], metric[2 * h + 1], EVEN_LANES);
            const I16x8 from_p1 = __builtin_shuffle(metric[2 * h], metric[2 * h + 1], ODD_LANES);
            for (int32_t g = h; g < 8; g += 4) {
                const I16x8 branch0 = select(negate_a[0][g], minus_a, a) + select(negate_b[0][g], minus_b, b);
                const I16x8 branch1 = select(negate_a[1][g], minus_a, a) + select(negate_b[1][g], minus_b, b);
                const I16x8 c0 = wrapping_add(from_p0, branch0);
                const I16x8 c1 = wrapping_add(from_p1, branch1);
                const I16x8 from_p1_mask = wrapping_sub(c1, c0) > 0;   // signed 16-bit difference > 0: -1 / 0
                next[g] = select(from_p1_mask, c1, c0);
                picked[g] = from_p1_mask & LANE_WEIGHT;
            }
        }
        // lane g of `byte_of_group` = the 8 decision bits of group g
        const I16x8 s01 = pair_sums(picked[0], picked[1]);
        const I16x8 s23 = pair_sums(picked[2], picked[3]);
        const I16x8 s45 = pair_sums(picked[4], picked[5]);
        const I16x8 s67 = pair_sums(picked[6], picked[7]);
        const I16x8 byte_of_group = pair_sums(pair_sums(s01, s23), pair_sums(s45, s67));
        uint64_t word = 0;
        for (int32_t g = 0; g < 8; g++)
            word |= static_cast<uint64_t>(static_cast<uint16_t>(byte_of_group[g])) << (8 * g);
        decisions[t] = word;
        for (int32_t g = 0; g < 8; g++)
            metric[g] = next[g];
    }
    for (int32_t g = 0; g < 8; g++)
        for (int32_t j = 0; j < 8; j++)
            final_metrics[8 * g + j] = static_cast<uint16_t>(metric[g][j]);
}

}  // namespace modem
