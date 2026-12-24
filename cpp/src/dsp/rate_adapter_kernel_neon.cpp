// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// NEON variant of the polyphase FIR of the RX rate adapter (task 0075 item 2b; MODEM_SIMD=neon, armhf only). The scalar kernel stays the specification and the test reference:
// this variant adds the same 16 products per component in another order (four lanes, then the lanes; float32, no -ffast-math), agreement 1e-5 of the output RMS (rate_adapter.test.cpp).
#include <arm_neon.h>

#include "base/span.h"
#include "dsp/rate_adapter_kernel.h"

namespace modem {

typedef std::complex<float> Cf;

// vld2q_f32 splits four complex inputs into a real and an imaginary register; four such loads cover the 16 taps of the phase.
void rate_adapter_fir_neon(Span<const float> table, int32_t up, int32_t step_m, int32_t phase, Span<const Cf> in, Span<Cf> out) {
    const int32_t count = static_cast<int32_t>(out.size());
    const Cf* in_pos = in.data();   // loop locals over data() (style guide 2.7): in_pos advances with the input position
    int32_t p = phase;
    for (int32_t k = 0; k < count; k++) {
        const float* h = table.data() + static_cast<ptrdiff_t>(RATE_ADAPTER_KERNEL_TAPS) * p;
        const float* x = reinterpret_cast<const float*>(in_pos);
        const float32x4x2_t d0 = vld2q_f32(x), d1 = vld2q_f32(x + 8), d2 = vld2q_f32(x + 16), d3 = vld2q_f32(x + 24);
        const float32x4_t h0 = vld1q_f32(h), h1 = vld1q_f32(h + 4), h2 = vld1q_f32(h + 8), h3 = vld1q_f32(h + 12);
        float32x4_t re = vmulq_f32(h0, d0.val[0]), im = vmulq_f32(h0, d0.val[1]);
        re = vmlaq_f32(re, h1, d1.val[0]);
        im = vmlaq_f32(im, h1, d1.val[1]);
        re = vmlaq_f32(re, h2, d2.val[0]);
        im = vmlaq_f32(im, h2, d2.val[1]);
        re = vmlaq_f32(re, h3, d3.val[0]);
        im = vmlaq_f32(im, h3, d3.val[1]);
        const float32x2_t re2 = vadd_f32(vget_low_f32(re), vget_high_f32(re));
        const float32x2_t im2 = vadd_f32(vget_low_f32(im), vget_high_f32(im));
        const float32x2_t r = vpadd_f32(re2, im2);   // {re sum, im sum}
        vst1_f32(reinterpret_cast<float*>(out.data() + k), r);
        p += step_m;
        in_pos += p / up;
        p %= up;
    }
}

}  // namespace modem
