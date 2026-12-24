// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "tx/pulse.h"

#include <cmath>

#include "base/check.h"
#include "base/error_or.h"
#include "base/span.h"
#include "modem_constants.h"

namespace modem {

namespace {

constexpr double PI = 3.141592653589793238462643383279;

// Modified Bessel function I0 by its power series sum ((x / 2)^k / k!)^2; converges quickly for the Kaiser arguments (beta <= about 20).
double bessel_i0(double x) {
    const double quarter_x2 = 0.25 * x * x;
    double term = 1.0;
    double sum = 1.0;
    for (int32_t k = 1; k < 500; k++) {
        term *= quarter_x2 / (static_cast<double>(k) * static_cast<double>(k));
        sum += term;
        if (term < 1e-17 * sum)
            break;
    }
    return sum;
}

// sounder/pulse.py rrc(): the unnormalised tap at time t (symbols); same three cases (centre, singular points, regular)
double rrc_value(double alpha, double t) {
    if (std::fabs(t) < 1e-9)
        return 1.0 - alpha + 4.0 * alpha / PI;
    if (std::fabs(std::fabs(4.0 * alpha * t) - 1.0) < 1e-9)
        return alpha / std::sqrt(2.0) * ((1.0 + 2.0 / PI) * std::sin(PI / (4.0 * alpha)) + (1.0 - 2.0 / PI) * std::cos(PI / (4.0 * alpha)));
    return (std::sin(PI * t * (1.0 - alpha)) + 4.0 * alpha * t * std::cos(PI * t * (1.0 + alpha))) / (PI * t * (1.0 - (4.0 * alpha * t) * (4.0 * alpha * t)));
}

// np.kaiser(M, beta)[i] without the constant 1 / I0(beta): it cancels in the renormalisation to unit energy
double kaiser_value(int32_t i, int32_t count, double beta) {
    const double half = 0.5 * static_cast<double>(count - 1);
    const double x = (static_cast<double>(i) - half) / half;
    const double radicand = 1.0 - x * x;
    return bessel_i0(beta * std::sqrt(radicand > 0.0 ? radicand : 0.0));
}

}  // namespace

int32_t rrc_tap_count(int32_t sps, int32_t span) { return span * sps + 1; }

ErrorOr<void> rrc_taps(double alpha, int32_t sps, int32_t span, double kaiser_beta, Span<float> out) {
    if (sps < 1 || span < 2 || (span * sps) % 2 != 0)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("rrc_taps: sps %d and span %d (span x sps must be even)", sps, span)};
    if (!(alpha > 0.0 && alpha < 1.0) || !(kaiser_beta >= 0.0))
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("rrc_taps: alpha %g outside (0, 1) or negative Kaiser beta %g", alpha, kaiser_beta)};
    const int32_t count = rrc_tap_count(sps, span);
    // impossible by construction: every caller creates its buffer with rrc_tap_count(sps, span) or RRC_TAPS[k] = 16 * sps + 1 (constant table)
    if (out.size() != count)
        fatal("rrc_taps: output size is not span * sps + 1");
    const int32_t half = span * sps / 2;
    // two passes in double (energy, then the scaled value), so the float taps are rounded once
    double energy = 0.0;
    for (int32_t i = 0; i < count; i++) {
        double h = rrc_value(alpha, static_cast<double>(i - half) / static_cast<double>(sps));
        if (kaiser_beta > 0.0)
            h *= kaiser_value(i, count, kaiser_beta);
        energy += h * h;
    }
    const double scale = 1.0 / std::sqrt(energy);
    for (int32_t i = 0; i < count; i++) {
        double h = rrc_value(alpha, static_cast<double>(i - half) / static_cast<double>(sps));
        if (kaiser_beta > 0.0)
            h *= kaiser_value(i, count, kaiser_beta);
        out[i] = static_cast<float>(h * scale);
    }
    return {};
}

void ramp_window(RampShape shape, Span<float> out) {
    const double n = static_cast<double>(out.size());
    for (ptrdiff_t i = 0; i < out.size(); i++) {
        const double t = (static_cast<double>(i) + 0.5) / n;
        const double raised_cosine = 0.5 - 0.5 * std::cos(PI * t);
        double w = raised_cosine;
        if (shape == RampShape::HANN_SQUARED)
            w = raised_cosine * raised_cosine;
        else if (shape == RampShape::BLACKMAN)
            w = 0.42 - 0.5 * std::cos(PI * t) + 0.08 * std::cos(2.0 * PI * t);
        out[i] = static_cast<float>(w);
    }
}

ErrorOr<void> shape_add_range(Span<const std::complex<float>> symbols, int32_t sps, Span<const float> taps, ptrdiff_t first, Span<std::complex<float>> out) {
    if (sps < 1 || taps.size() < 1)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("shape_add: sps %d and %td taps", sps, taps.size())};
    const ptrdiff_t n_symbols = symbols.size();
    const ptrdiff_t n_taps = taps.size();
    const ptrdiff_t n_full = n_symbols * sps + n_taps - 1;
    if (first < 0 || first + out.size() > n_full)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("shape_add: samples %td .. %td of a convolution of %td samples (%td symbols at sps %d with %td taps)", first,
                                    first + out.size(), n_full, n_symbols, sps, n_taps)};
    // output-oriented: sample n collects symbol k through tap n - k x sps, for the k with 0 <= n - k x sps < n_taps (at most ceil(taps / sps))
    for (ptrdiff_t i = 0; i < out.size(); i++) {
        const ptrdiff_t n = first + i;
        ptrdiff_t k = n / sps;
        if (k > n_symbols - 1)
            k = n_symbols - 1;
        ptrdiff_t tap = n - k * sps;
        float re = 0.0f;
        float im = 0.0f;
        while (k >= 0 && tap < n_taps) {
            re += symbols[k].real() * taps[tap];
            im += symbols[k].imag() * taps[tap];
            k--;
            tap += sps;
        }
        out[i] = std::complex<float>(out[i].real() + re, out[i].imag() + im);
    }
    return {};
}

ErrorOr<void> shape_add(Span<const std::complex<float>> symbols, int32_t sps, Span<const float> taps, Span<std::complex<float>> out) {
    if (sps < 1 || taps.size() < 1)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("shape_add: sps %d and %td taps", sps, taps.size())};
    const ptrdiff_t n_full = symbols.size() * sps + taps.size() - 1;
    // impossible by construction (caller duty): out is carved from symbols * sps + taps - 1; no library caller (render_block uses shape_add_range)
    if (out.size() != n_full)
        fatal("shape_add: output size is not symbols * sps + taps - 1");
    return shape_add_range(symbols, sps, taps, 0, out);
}

}  // namespace modem
