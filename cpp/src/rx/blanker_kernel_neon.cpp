// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// NEON variant of the blanker's block-power kernel (task 0074 item 4d; MODEM_SIMD=neon, armhf only). The scalar kernel (symmetric fold, blanker_kernel_scalar.cpp) stays the
// specification; this variant works on the 65 taps without the fold and adds the terms in another order (float32, no fused multiply-add), agreement 1e-5 of the output RMS.
//
// Nine outputs of a block at positions p0 .. p0 + 8: four q accumulators hold the outputs in pairs (lanes (re, im, re, im) of outputs p0 + 2k and p0 + 2k + 1; one 128-bit load
// of two consecutive mixed samples feeds one tap), one d accumulator holds output p0 + 8. Every output adds its taps in the same order, whatever the batching.
#include <arm_neon.h>

#include "base/check.h"
#include "base/span.h"
#include "rx/blanker_kernel.h"

namespace modem {

typedef std::complex<float> Cf;

void blanker_block_power_neon(Span<const float> taps, Span<const Cf> u, Span<float> pw) {
    MODULE_ASSERT(taps.size() == BLANKER_TAPS, "blanker kernel: 65 taps expected");
    MODULE_ASSERT(u.size() == BLANKER_BLOCK * pw.size() + BLANKER_TAPS - 1, "blanker kernel: u must hold 9 n + 64 samples");
    const float* h = taps.data();
    const float* x = reinterpret_cast<const float*>(u.data());
    for (ptrdiff_t b = 0; b < pw.size(); b++) {
        const float* p = x + 2 * BLANKER_BLOCK * b;   // floats of the first tap input of the first output
        float32x4_t a0 = vdupq_n_f32(0.0f), a1 = a0, a2 = a0, a3 = a0;
        float32x2_t a4 = vdup_n_f32(0.0f);
        for (int32_t t = 0; t + 1 < BLANKER_TAPS; t += 2) {
            const float32x2_t ht = vld1_f32(h + t);   // taps t, t + 1
            const float* q = p + 2 * t;
            a0 = vmlaq_lane_f32(a0, vld1q_f32(q), ht, 0);
            a1 = vmlaq_lane_f32(a1, vld1q_f32(q + 4), ht, 0);
            a2 = vmlaq_lane_f32(a2, vld1q_f32(q + 8), ht, 0);
            a3 = vmlaq_lane_f32(a3, vld1q_f32(q + 12), ht, 0);
            a4 = vmla_lane_f32(a4, vld1_f32(q + 16), ht, 0);
            a0 = vmlaq_lane_f32(a0, vld1q_f32(q + 2), ht, 1);
            a1 = vmlaq_lane_f32(a1, vld1q_f32(q + 6), ht, 1);
            a2 = vmlaq_lane_f32(a2, vld1q_f32(q + 10), ht, 1);
            a3 = vmlaq_lane_f32(a3, vld1q_f32(q + 14), ht, 1);
            a4 = vmla_lane_f32(a4, vld1_f32(q + 18), ht, 1);
        }
        {   // tap 64
            const float* q = p + 2 * (BLANKER_TAPS - 1);
            a0 = vmlaq_n_f32(a0, vld1q_f32(q), h[BLANKER_TAPS - 1]);
            a1 = vmlaq_n_f32(a1, vld1q_f32(q + 4), h[BLANKER_TAPS - 1]);
            a2 = vmlaq_n_f32(a2, vld1q_f32(q + 8), h[BLANKER_TAPS - 1]);
            a3 = vmlaq_n_f32(a3, vld1q_f32(q + 12), h[BLANKER_TAPS - 1]);
            a4 = vmla_n_f32(a4, vld1_f32(q + 16), h[BLANKER_TAPS - 1]);
        }
        float32x4_t sq = vmulq_f32(a0, a0);
        sq = vmlaq_f32(sq, a1, a1);
        sq = vmlaq_f32(sq, a2, a2);
        sq = vmlaq_f32(sq, a3, a3);
        float32x2_t s2 = vadd_f32(vget_low_f32(sq), vget_high_f32(sq));
        s2 = vmla_f32(s2, a4, a4);
        pw[b] = (vget_lane_f32(s2, 0) + vget_lane_f32(s2, 1)) / static_cast<float>(BLANKER_BLOCK);
    }
}

// Mixing, 4 complex samples per step: vld2q_f32 splits re / im, vmulq + vmlsq (two roundings, as in the scalar specification), vst2q_f32 joins them.
// The tail (n mod 4) uses the scalar expressions of the specification.
void blanker_mix_neon(Span<const Cf> x, Span<const Cf> w, Span<Cf> out) {
    MODULE_ASSERT(x.size() == w.size() && x.size() == out.size(), "blanker mix: x, table slice and out must have one length");
    const float* px = reinterpret_cast<const float*>(x.data());
    const float* pw = reinterpret_cast<const float*>(w.data());
    float* po = reinterpret_cast<float*>(out.data());
    const ptrdiff_t n = x.size();
    ptrdiff_t i = 0;
    for (; i + 4 <= n; i += 4) {
        const float32x4x2_t v = vld2q_f32(px + 2 * i);
        const float32x4x2_t t = vld2q_f32(pw + 2 * i);
        float32x4x2_t r;
        r.val[0] = vmlsq_f32(vmulq_f32(v.val[0], t.val[0]), v.val[1], t.val[1]);
        r.val[1] = vmlaq_f32(vmulq_f32(v.val[0], t.val[1]), v.val[1], t.val[0]);
        vst2q_f32(po + 2 * i, r);
    }
    for (; i < n; i++) {
        const Cf a = x[i];
        const Cf t = w[i];
        out[i] = Cf(a.real() * t.real() - a.imag() * t.imag(), a.real() * t.imag() + a.imag() * t.real());
    }
}

}  // namespace modem
