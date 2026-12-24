// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "rx/decimator.h"

#include <cmath>
#include <cstring>
#include <utility>

#include "base/check.h"
#include "base/string.h"

namespace modem {

typedef std::complex<float> Cf;

namespace {

// Modified Bessel function I0 by its power series (the Kaiser argument beta = 5 converges in a few dozen terms).
double bessel_i0(double x) {
    double term = 1.0, sum = 1.0;
    const double q = 0.25 * x * x;
    for (int32_t k = 1; k < 200 && term > 1e-18 * sum; k++) {
        term *= q / (static_cast<double>(k) * static_cast<double>(k));
        sum += term;
    }
    return sum;
}

}  // namespace

void decimator_taps(Span<float> out) {
    // impossible by construction: the only caller (Decimator::create) creates the buffer with DECIMATOR_TAPS on the line before
    if (out.size() != DECIMATOR_TAPS)
        fatal("decimator_taps: output size is not DECIMATOR_TAPS");
    const double pi = 3.14159265358979323846;
    const double cutoff = 1.0 / DECIMATOR_FACTOR, beta = 5.0, alpha = 0.5 * (DECIMATOR_TAPS - 1);
    double h[DECIMATOR_TAPS];
    double sum = 0.0;
    for (int32_t i = 0; i < DECIMATOR_TAPS; i++) {
        const double m = i - alpha;
        const double x = pi * cutoff * m;
        const double sinc = x == 0.0 ? 1.0 : std::sin(x) / x;
        const double r = (i - alpha) / alpha;
        const double w = bessel_i0(beta * std::sqrt(1.0 - r * r > 0.0 ? 1.0 - r * r : 0.0)) / bessel_i0(beta);
        h[i] = cutoff * sinc * w;
        sum += h[i];
    }
    for (int32_t i = 0; i < DECIMATOR_TAPS; i++)
        out[i] = static_cast<float>(h[i] / sum);
}

int32_t decimated_length(int32_t n_in) { return (n_in + DECIMATOR_FACTOR - 1) / DECIMATOR_FACTOR; }

Decimator::Decimator(Buffer<float>&& taps, Buffer<Cf>&& history)
    : m_taps(std::move(taps)), m_history(std::move(history)), m_n_in(0), m_m_out(0) {}

Decimator::Decimator(Decimator&& other)
    : m_taps(std::move(other.m_taps)), m_history(std::move(other.m_history)), m_n_in(other.m_n_in), m_m_out(other.m_m_out) {}

ErrorOr<Decimator> Decimator::create() {
    Buffer<float> t = TRY(Buffer<float>::create(DECIMATOR_TAPS));
    auto history = TRY(Buffer<Cf>::create(2 * DECIMATOR_DELAY));
    decimator_taps(t.span());
    return Decimator(std::move(t), std::move(history));
}

void Decimator::reset() {
    m_history.fill_zero();
    m_n_in = 0;
    m_m_out = 0;
}

void Decimator::decimate(Span<const Cf> y, Span<Cf> out) const {
    const int64_t n = y.size();
    if (out.size() != decimated_length(static_cast<int32_t>(n)))
        fatal("Decimator::decimate: output size is not ceil(n / 4)");
    for (int64_t m = 0; m < out.size(); m++) {
        const int64_t centre = DECIMATOR_FACTOR * m + DECIMATOR_DELAY;   // input index of tap 0
        // taps k with 0 <= centre - k < n
        int64_t k0 = centre - (n - 1);
        if (k0 < 0)
            k0 = 0;
        int64_t k1 = centre;
        if (k1 > DECIMATOR_TAPS - 1)
            k1 = DECIMATOR_TAPS - 1;
        float re = 0.0f, im = 0.0f;
        for (int64_t k = k0; k <= k1; k++) {
            const Cf v = y[centre - k];
            re += m_taps[k] * v.real();
            im += m_taps[k] * v.imag();
        }
        out[m] = Cf(re, im);
    }
}

int32_t Decimator::advance(Span<const Cf> x, Span<Cf> out) {
    const int64_t n_new = x.size();
    const int64_t n_in_after = m_n_in + n_new;
    // last output m with 4 m + 40 <= n_in_after - 1
    const int64_t last = n_in_after - 1 - DECIMATOR_DELAY >= 0 ? (n_in_after - 1 - DECIMATOR_DELAY) / DECIMATOR_FACTOR : -1;
    int32_t produced = 0;
    for (int64_t m = m_m_out; m <= last; m++) {
        const int64_t centre = DECIMATOR_FACTOR * m + DECIMATOR_DELAY;   // absolute input index of tap 0
        float re = 0.0f, im = 0.0f;
        for (int32_t k = 0; k < DECIMATOR_TAPS; k++) {
            const int64_t idx = centre - k;   // absolute input index; zeros before the stream
            if (idx < 0)
                break;
            Cf v;
            if (idx >= m_n_in)
                v = x[idx - m_n_in];
            else
                v = m_history[idx - (m_n_in - 2 * DECIMATOR_DELAY)];   // history holds inputs n_in - 80 .. n_in - 1
            re += m_taps[k] * v.real();
            im += m_taps[k] * v.imag();
        }
        if (produced >= out.size())
            fatal("Decimator::advance: output span too small");
        out[produced++] = Cf(re, im);
    }
    if (last + 1 > m_m_out)
        m_m_out = last + 1;
    // history := last 80 inputs of (old history + x)
    Cf next[2 * DECIMATOR_DELAY];
    for (int32_t j = 0; j < 2 * DECIMATOR_DELAY; j++) {
        const int64_t idx = n_in_after - 2 * DECIMATOR_DELAY + j;   // absolute input index
        if (idx < 0)
            next[j] = Cf(0.0f, 0.0f);
        else if (idx >= m_n_in)
            next[j] = x[idx - m_n_in];
        else
            next[j] = m_history[idx - (m_n_in - 2 * DECIMATOR_DELAY)];
    }
    for (int32_t j = 0; j < 2 * DECIMATOR_DELAY; j++)
        m_history[j] = next[j];
    m_n_in = n_in_after;
    return produced;
}

}  // namespace modem
