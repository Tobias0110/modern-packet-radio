// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// NEON variant of the decimating FIR of the idle stage (task 0074 item 4d; MODEM_SIMD=neon, armhf only). The scalar kernel of idle_kernel_scalar.cpp stays the specification and
// the test reference: this variant adds the same terms in another order (float32, no fused multiply-add, no -ffast-math), agreement 1e-5 of the output RMS (idle_kernel.test.cpp).
// Written and measured on the board and dropped again (analysis/results/idle_board_0074/report.md, rule: a kernel stays only if its stage improves by more than 10 %):
// idle_gate_row (NEON 1.17 us against 1.01 us scalar per call, slower) and idle_max_norm (0.77 against 0.91 us, 2.7 % of the gate stage). idle_window_sums has no NEON
// variant: the sums are double (the NEON of the A7 has no double precision) and the stage is 2.3 ms per second of input.
#include <arm_neon.h>

#include "base/check.h"
#include "base/span.h"
#include "rx/idle_kernel.h"

namespace modem {

typedef std::complex<float> Cf;

namespace {

static constexpr int32_t MAX_TAP_PAIRS = 128;   // up to 256 taps (the idle stage uses 125 and 129)

}  // namespace

// out[j] = sum_u taps[u] x in[step j + u]. One q register holds the partial sums of the even taps in lanes 0-1 and of the odd taps in lanes 2-3 (data: two consecutive complex
// samples in one 128-bit load; taps: duplicated pairs, built once per call); eight outputs at a time share the tap loads. The two halves are added at the end.
void idle_fir_neon(Span<const float> taps, Span<const Cf> in, int32_t step, Span<Cf> out) {
    const int32_t n_taps = static_cast<int32_t>(taps.size());
    const int32_t count = static_cast<int32_t>(out.size());
    MODULE_ASSERT(n_taps >= 1 && n_taps <= 2 * MAX_TAP_PAIRS, "idle_fir_neon: too many taps");
    const int32_t pairs = n_taps / 2;
    float dup[4 * MAX_TAP_PAIRS];
    for (int32_t p = 0; p < pairs; p++) {
        dup[4 * p] = dup[4 * p + 1] = taps[2 * p];
        dup[4 * p + 2] = dup[4 * p + 3] = taps[2 * p + 1];
    }
    const float tail_tap = (n_taps & 1) != 0 ? taps[n_taps - 1] : 0.0f;
    const float* x = reinterpret_cast<const float*>(in.data());
    const ptrdiff_t stride = 2 * static_cast<ptrdiff_t>(step);   // floats between the inputs of consecutive outputs
    int32_t j = 0;
    for (; j + 8 <= count; j += 8) {
        const float* b = x + stride * j;
        float32x4_t a0 = vdupq_n_f32(0.0f), a1 = a0, a2 = a0, a3 = a0, a4 = a0, a5 = a0, a6 = a0, a7 = a0;
        for (int32_t p = 0; p < pairs; p++) {
            const float32x4_t h = vld1q_f32(dup + 4 * p);
            const float* q = b + 4 * p;
            a0 = vmlaq_f32(a0, vld1q_f32(q), h);
            a1 = vmlaq_f32(a1, vld1q_f32(q + stride), h);
            a2 = vmlaq_f32(a2, vld1q_f32(q + 2 * stride), h);
            a3 = vmlaq_f32(a3, vld1q_f32(q + 3 * stride), h);
            a4 = vmlaq_f32(a4, vld1q_f32(q + 4 * stride), h);
            a5 = vmlaq_f32(a5, vld1q_f32(q + 5 * stride), h);
            a6 = vmlaq_f32(a6, vld1q_f32(q + 6 * stride), h);
            a7 = vmlaq_f32(a7, vld1q_f32(q + 7 * stride), h);
        }
        float32x2_t r[8] = {vadd_f32(vget_low_f32(a0), vget_high_f32(a0)), vadd_f32(vget_low_f32(a1), vget_high_f32(a1)),
                            vadd_f32(vget_low_f32(a2), vget_high_f32(a2)), vadd_f32(vget_low_f32(a3), vget_high_f32(a3)),
                            vadd_f32(vget_low_f32(a4), vget_high_f32(a4)), vadd_f32(vget_low_f32(a5), vget_high_f32(a5)),
                            vadd_f32(vget_low_f32(a6), vget_high_f32(a6)), vadd_f32(vget_low_f32(a7), vget_high_f32(a7))};
        if ((n_taps & 1) != 0)
            for (int32_t k = 0; k < 8; k++)
                r[k] = vmla_n_f32(r[k], vld1_f32(b + stride * k + 2 * (n_taps - 1)), tail_tap);
        for (int32_t k = 0; k < 8; k++)
            vst1_f32(reinterpret_cast<float*>(out.data() + j + k), r[k]);
    }
    for (; j < count; j++) {
        const float* b = x + stride * j;
        float32x4_t a = vdupq_n_f32(0.0f);
        for (int32_t p = 0; p < pairs; p++)
            a = vmlaq_f32(a, vld1q_f32(b + 4 * p), vld1q_f32(dup + 4 * p));
        float32x2_t r = vadd_f32(vget_low_f32(a), vget_high_f32(a));
        if ((n_taps & 1) != 0)
            r = vmla_n_f32(r, vld1_f32(b + 2 * (n_taps - 1)), tail_tap);
        vst1_f32(reinterpret_cast<float*>(out.data() + j), r);
    }
}

}  // namespace modem
