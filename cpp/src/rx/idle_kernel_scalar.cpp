// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "base/span.h"
#include "rx/idle_kernel.h"

namespace modem {

typedef std::complex<float> Cf;

void idle_fir_scalar(Span<const float> taps, Span<const Cf> in, int32_t step, Span<Cf> out) {
    const int32_t n_taps = static_cast<int32_t>(taps.size());
    const int32_t count = static_cast<int32_t>(out.size());
    for (int32_t j = 0; j < count; j++) {
        const Cf* x = in.data() + static_cast<ptrdiff_t>(step) * j;   // loop local over data() (style guide 2.7)
        float re = 0.0f, im = 0.0f;
        for (int32_t u = 0; u < n_taps; u++) {
            re += taps[u] * x[u].real();
            im += taps[u] * x[u].imag();
        }
        out[j] = Cf(re, im);
    }
}

float idle_gate_row_scalar(Span<const Cf> m, int32_t stride, Span<const Cf> pre_conj, Span<Cf> row) {
    const int32_t n = static_cast<int32_t>(row.size());
    float energy = 0.0f;
    for (int32_t k = 0; k < n; k++) {
        const Cf v = m[static_cast<ptrdiff_t>(stride) * k];
        energy += v.real() * v.real() + v.imag() * v.imag();
        const Cf p = pre_conj[k];
        row[k] = Cf(v.real() * p.real() - v.imag() * p.imag(), v.real() * p.imag() + v.imag() * p.real());
    }
    return energy;
}

float idle_max_norm_scalar(Span<const Cf> v) {
    const int32_t n = static_cast<int32_t>(v.size());
    float peak = 0.0f;
    for (int32_t k = 0; k < n; k++) {
        const float p = v[k].real() * v[k].real() + v[k].imag() * v[k].imag();
        if (p > peak)
            peak = p;
    }
    return peak;
}

void idle_window_sums_scalar(Span<const Cf> z, int32_t w, Span<double> sums) {
    const int32_t n = static_cast<int32_t>(z.size());
    double acc = 0.0;
    for (int32_t i = 0; i < w; i++) {
        const double re = static_cast<double>(z[i].real()), im = static_cast<double>(z[i].imag());
        acc += re * re + im * im;
    }
    sums[0] = acc;
    for (int32_t i = 1; i <= n - w; i++) {
        const double a = static_cast<double>(z[i - 1].real()), b = static_cast<double>(z[i - 1].imag());
        const double c = static_cast<double>(z[i + w - 1].real()), d = static_cast<double>(z[i + w - 1].imag());
        acc += (c * c + d * d) - (a * a + b * b);
        if (acc < 0.0)
            acc = 0.0;
        sums[i] = acc;
    }
}

}  // namespace modem
