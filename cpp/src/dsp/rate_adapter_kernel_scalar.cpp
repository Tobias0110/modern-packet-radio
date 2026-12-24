// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "base/span.h"
#include "dsp/rate_adapter_kernel.h"

namespace modem {

typedef std::complex<float> Cf;

void rate_adapter_fir_scalar(Span<const float> table, int32_t up, int32_t step_m, int32_t phase, Span<const Cf> in, Span<Cf> out) {
    const int32_t count = static_cast<int32_t>(out.size());
    const Cf* x = in.data();   // loop locals over data() (style guide 2.7): x advances with the input position
    int32_t p = phase;
    for (int32_t k = 0; k < count; k++) {
        const float* h = table.data() + static_cast<ptrdiff_t>(RATE_ADAPTER_KERNEL_TAPS) * p;
        float re = 0.0f, im = 0.0f;
        for (int32_t u = 0; u < RATE_ADAPTER_KERNEL_TAPS; u++) {
            re += h[u] * x[u].real();
            im += h[u] * x[u].imag();
        }
        out[k] = Cf(re, im);
        p += step_m;
        x += p / up;
        p %= up;
    }
}

}  // namespace modem
