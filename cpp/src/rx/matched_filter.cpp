// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "rx/matched_filter.h"

#include <utility>

#include "base/check.h"

namespace modem {

typedef std::complex<float> Cf;

MatchedFilter::MatchedFilter(Fft&& fft, Buffer<Cf>&& spectrum, Buffer<Cf>&& x, int32_t taps, int32_t n)
    : m_fft(std::move(fft)), m_h(std::move(spectrum)), m_x(std::move(x)), m_taps(taps), m_n(n) {}

MatchedFilter::MatchedFilter(MatchedFilter&& other)
    : m_fft(std::move(other.m_fft)), m_h(std::move(other.m_h)), m_x(std::move(other.m_x)), m_taps(other.m_taps), m_n(other.m_n) {}

ErrorOr<MatchedFilter> MatchedFilter::create(Span<const float> taps, int32_t fft_size) {
    const int32_t t = static_cast<int32_t>(taps.size());
    if (t < 1 || fft_size < 2 * t)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("MatchedFilter: fft size %d below twice the %d taps", fft_size, t)};
    auto fft = TRY(Fft::create(fft_size));
    auto spectrum = TRY(Buffer<Cf>::create(fft_size));
    auto x = TRY(Buffer<Cf>::create(fft_size));
    // the taps in the window order of the convolution: out[i] = y[i + taps - 1] with y = x * h
    for (int32_t k = 0; k < t; k++)
        x[k] = Cf(taps[k], 0.0f);
    fft.forward(x.const_span(), spectrum.span());
    x.fill_zero();
    return MatchedFilter(std::move(fft), std::move(spectrum), std::move(x), t, fft_size);
}

void MatchedFilter::run(Span<Cf> out) {
    const int32_t count = static_cast<int32_t>(out.size());
    MODULE_ASSERT(count >= 1 && count <= block_outputs(), "MatchedFilter::run count out of range");
    m_fft.forward(m_x.const_span(), m_x.span());
    for (int32_t k = 0; k < m_n; k++) {
        const float xr = m_x[k].real(), xi = m_x[k].imag();
        const float hr = m_h[k].real(), hi = m_h[k].imag();
        m_x[k] = Cf(xr * hr - xi * hi, xr * hi + xi * hr);
    }
    m_fft.inverse(m_x.const_span(), m_x.span());
    // overlap-save: the first taps - 1 results are wrapped around, the rest is the linear convolution
    for (int32_t i = 0; i < count; i++)
        out[i] = m_x[i + m_taps - 1];
}

void mf_direct(Span<const float> taps, Span<const double> x_re, Span<const double> x_im, Span<Cf> out) {
    const int32_t t = static_cast<int32_t>(taps.size());
    const int32_t count = static_cast<int32_t>(out.size());
    for (int32_t i = 0; i < count; i++) {
        double re = 0.0, im = 0.0;
        for (int32_t k = 0; k < t; k++) {   // x[i + k] pairs with h[taps - 1 - k]
            const double ht = taps[t - 1 - k];
            re += ht * x_re[i + k];
            im += ht * x_im[i + k];
        }
        out[i] = Cf(static_cast<float>(re), static_cast<float>(im));
    }
}

}  // namespace modem
