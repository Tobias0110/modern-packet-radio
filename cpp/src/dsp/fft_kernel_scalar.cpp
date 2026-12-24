// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Scalar FFT kernel (task 0073 item 5b): iterative radix-2 decimation in time. The specification of the FFT; float32 data, the
// butterflies written on the real and imaginary parts (no std::complex multiply: no NaN-recovery call, no -fcx-limited-range).
#include "dsp/fft_kernel.h"

#include <utility>

#include "base/check.h"

namespace modem {

void fft_transform_scalar(const FftTables& tables, Span<const std::complex<float>> in, Span<std::complex<float>> out, bool inverse) {
    const int32_t n = tables.n;
    MODULE_ASSERT(in.size() == n && out.size() == n, "fft_transform: input or output size is not the transform size");
    MODULE_ASSERT(in.data() == out.data() || in.data() + n <= out.data() || out.data() + n <= in.data(), "fft_transform: partially overlapping input and output");
    // bit-reversal permutation into out
    if (in.data() == out.data()) {
        for (int32_t i = 0; i < n; i++) {
            const int32_t j = tables.bit_reverse[i];
            if (i < j)
                std::swap(out[i], out[j]);
        }
    } else {
        for (int32_t i = 0; i < n; i++)
            out[tables.bit_reverse[i]] = in[i];
    }
    float* a = reinterpret_cast<float*>(out.data());   // std::complex<float> is two floats (re, im), array-oriented access is guaranteed
    const float* w = reinterpret_cast<const float*>(tables.twiddle.data());
    const float sign = inverse ? -1.0f : 1.0f;   // inverse: conjugate the twiddle (imaginary part sign)
    for (int32_t len = 2; len <= n; len <<= 1) {
        const int32_t half = len >> 1;
        const int32_t step = n / len;
        for (int32_t i = 0; i < n; i += len) {
            for (int32_t j = 0; j < half; j++) {
                const float wr = w[2 * j * step];
                const float wi = sign * w[2 * j * step + 1];
                float* p = a + 2 * (i + j);
                float* q = a + 2 * (i + j + half);
                const float vr = q[0] * wr - q[1] * wi;
                const float vi = q[0] * wi + q[1] * wr;
                q[0] = p[0] - vr;
                q[1] = p[1] - vi;
                p[0] = p[0] + vr;
                p[1] = p[1] + vi;
            }
        }
    }
}

}  // namespace modem
