// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "rx/blanker_kernel.h"

#include "base/check.h"
#include "base/span.h"

namespace modem {

typedef std::complex<float> Cf;

void blanker_block_power_scalar(Span<const float> taps, Span<const Cf> u, Span<float> pw) {
    MODULE_ASSERT(taps.size() == BLANKER_TAPS, "blanker kernel: 65 taps expected");
    MODULE_ASSERT(u.size() == BLANKER_BLOCK * pw.size() + BLANKER_TAPS - 1, "blanker kernel: u must hold 9 n + 64 samples");
    const float* h = taps.data();
    const Cf* x = u.data();
    for (ptrdiff_t b = 0; b < pw.size(); b++) {
        float sum = 0.0f;
        for (int32_t i = 0; i < BLANKER_BLOCK; i++) {
            const Cf* p = x + b * BLANKER_BLOCK + i;
            // symmetric taps: (p[t] + p[64 - t]) h[t] for t < 32, then the centre tap
            float re = h[32] * p[32].real();
            float im = h[32] * p[32].imag();
            for (int32_t t = 0; t < 32; t++) {
                re += h[t] * (p[t].real() + p[64 - t].real());
                im += h[t] * (p[t].imag() + p[64 - t].imag());
            }
            sum += re * re + im * im;
        }
        pw[b] = sum / static_cast<float>(BLANKER_BLOCK);
    }
}

void blanker_mix_scalar(Span<const Cf> x, Span<const Cf> w, Span<Cf> out) {
    MODULE_ASSERT(x.size() == w.size() && x.size() == out.size(), "blanker mix: x, table slice and out must have one length");
    for (ptrdiff_t i = 0; i < x.size(); i++) {
        const Cf v = x[i];
        const Cf t = w[i];
        out[i] = Cf(v.real() * t.real() - v.imag() * t.imag(), v.real() * t.imag() + v.imag() * t.real());
    }
}

}  // namespace modem
