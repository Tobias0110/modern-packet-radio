// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "dsp/tx_rate_adapter.h"

#include <cmath>
#include <utility>

#include "base/check.h"
#include "base/string.h"
#include "modem_constants.h"

namespace modem {

typedef std::complex<float> Cf;

namespace {

static constexpr int32_t TAPS = 16;
static constexpr double CORE_RATE_HZ = 226400.0;

// The series of the tools' proxy (80 terms, no early exit): kept as it was so that the table is bit-identical to the one of the earlier loop runs.
double bessel_i0(double x) {
    double sum = 1.0, term = 1.0;
    for (int32_t k = 1; k < 80; k++) {
        term *= (x / (2.0 * k)) * (x / (2.0 * k));
        sum += term;
    }
    return sum;
}

}  // namespace

TxRateAdapter::TxRateAdapter(Buffer<float>&& table, int32_t up, int32_t down) : m_table(std::move(table)), m_up(up), m_down(down) {}

TxRateAdapter::TxRateAdapter(TxRateAdapter&& other) : m_table(std::move(other.m_table)), m_up(other.m_up), m_down(other.m_down) {}

ErrorOr<TxRateAdapter> TxRateAdapter::create(int32_t io_rate_hz) {
    for (size_t i = 0; i < RATE_ADAPTER_IO_RATES_HZ_COUNT; i++)
        if (RATE_ADAPTER_IO_RATES_HZ[i] == io_rate_hz)
            return create(RATE_ADAPTER_RX_M[i], RATE_ADAPTER_RX_L[i], RATE_ADAPTER_FC_HZ[i]);
    return Error{ErrorCode::NOT_SUPPORTED, String::format("TxRateAdapter: no design for the io rate %d Hz (192000, 150000, 200000)", static_cast<int>(io_rate_hz))};
}

ErrorOr<TxRateAdapter> TxRateAdapter::create(int32_t up, int32_t down, double cutoff_hz) {
    if (up < 1 || down < 1)
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::from_literal("TxRateAdapter: up and down must be positive")};
    const int32_t taps = TAPS * up;
    const double pi = 3.14159265358979323846;
    const double fup = CORE_RATE_HZ * up;
    const double fc = cutoff_hz / fup;
    const double i0b = bessel_i0(9.0);
    auto table = TRY(Buffer<float>::create(static_cast<ptrdiff_t>(up) * TAPS));
    for (int32_t i = 0; i < taps; i++) {
        const double n = i - 0.5 * (taps - 1);
        const double x = 2.0 * fc * n;
        const double sinc = std::fabs(x) < 1e-12 ? 1.0 : std::sin(pi * x) / (pi * x);
        const double r = 2.0 * i / (taps - 1) - 1.0;
        const double w = bessel_i0(9.0 * std::sqrt(1.0 - r * r)) / i0b;
        const double h = 2.0 * fc * sinc * w * up;
        const int32_t p = i % up, m = i / up;
        table[static_cast<ptrdiff_t>(p) * TAPS + m] = static_cast<float>(h);
    }
    return TxRateAdapter(std::move(table), up, down);
}

int64_t TxRateAdapter::output_length(int64_t n_in) const { return (n_in * m_up + m_down - 1) / m_down + 8; }

void TxRateAdapter::resample(Span<const Cf> x, int64_t first, Span<Cf> out) const {
    const int64_t n_in = x.size();
    const int64_t count = out.size();
    for (int64_t j = 0; j < count; j++) {
        const int64_t pos = (first + j) * m_down;
        const int64_t i0 = pos / m_up;
        const int32_t p = static_cast<int32_t>(pos - i0 * m_up);
        const Span<const float> h = m_table.const_span().slice(static_cast<ptrdiff_t>(p) * TAPS, TAPS);
        float re = 0.0f, im = 0.0f;
        if (i0 - 15 >= 0 && i0 < n_in) {
            for (int32_t m = 0; m < TAPS; m++) {
                const Cf v = x[i0 - m];
                re += v.real() * h[m];
                im += v.imag() * h[m];
            }
        } else {
            for (int32_t m = 0; m < TAPS; m++) {
                const int64_t idx = i0 - m;
                if (idx >= 0 && idx < n_in) {
                    re += x[idx].real() * h[m];
                    im += x[idx].imag() * h[m];
                }
            }
        }
        out[j] = Cf(re, im);
    }
}

}  // namespace modem
