// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "dsp/rate_adapter.h"

#include <cmath>
#include <cstring>
#include <utility>

#include "base/check.h"
#include "base/closed_types.h"
#include "base/string.h"
#include "dsp/rate_adapter_kernel.h"
#include "modem_constants.h"

namespace modem {

typedef std::complex<float> Cf;

static_assert(RATE_ADAPTER_TAPS_PER_PHASE == RATE_ADAPTER_KERNEL_TAPS, "the kernel is written for the generated number of taps per phase");
static_assert(RATE_ADAPTER_IO_RATES_HZ_COUNT == RATE_ADAPTER_RX_L_COUNT && RATE_ADAPTER_IO_RATES_HZ_COUNT == RATE_ADAPTER_RX_M_COUNT
                  && RATE_ADAPTER_IO_RATES_HZ_COUNT == RATE_ADAPTER_FC_HZ_COUNT,
              "one design per io rate");

namespace {

static constexpr int32_t TAPS = RATE_ADAPTER_KERNEL_TAPS;
static constexpr int32_t HISTORY = TAPS - 1;

// Modified Bessel function I0 by its power series, double precision (agrees with numpy.i0 to about 1e-16 relative for 0 <= x <= 9).
double bessel_i0(double x) {
    const double q = 0.25 * x * x;
    double term = 1.0, sum = 1.0;
    for (int32_t k = 1; k < 200; k++) {
        term *= q / (static_cast<double>(k) * static_cast<double>(k));
        sum += term;
        if (term < 1e-18 * sum)
            break;
    }
    return sum;
}

}  // namespace

RateAdapter::RateAdapter(Buffer<float>&& table, Buffer<Cf>&& work, int32_t io_rate, int32_t up, int32_t down, double fc_hz, int32_t max_block)
    : m_table(std::move(table)),
      m_work(std::move(work)),
      m_io_rate(io_rate),
      m_up(up),
      m_down(down),
      m_fc(fc_hz / (static_cast<double>(io_rate) * static_cast<double>(up))),
      m_i0_beta(bessel_i0(RATE_ADAPTER_KAISER_BETA)),
      m_max_block(max_block),
      m_n_in(0),
      m_m_out(0) {}

RateAdapter::RateAdapter(RateAdapter&& other)
    : m_table(std::move(other.m_table)),
      m_work(std::move(other.m_work)),
      m_io_rate(other.m_io_rate),
      m_up(other.m_up),
      m_down(other.m_down),
      m_fc(other.m_fc),
      m_i0_beta(other.m_i0_beta),
      m_max_block(other.m_max_block),
      m_n_in(other.m_n_in),
      m_m_out(other.m_m_out) {}

ErrorOr<RateAdapter> RateAdapter::create(int32_t io_rate_hz, int32_t max_block) {
    if (max_block < 1)
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::from_literal("RateAdapter: max_block must be positive")};
    int32_t design = -1;
    for (size_t i = 0; i < RATE_ADAPTER_IO_RATES_HZ_COUNT; i++)
        if (RATE_ADAPTER_IO_RATES_HZ[i] == io_rate_hz)
            design = static_cast<int32_t>(i);
    if (design < 0)
        return Error{ErrorCode::NOT_SUPPORTED, String::format("RateAdapter: no design for the io rate %d Hz (192000, 150000, 200000)", static_cast<int>(io_rate_hz))};
    const int32_t up = RATE_ADAPTER_RX_L[design];
    auto table = TRY(Buffer<float>::create(static_cast<ptrdiff_t>(up) * TAPS));
    auto work = TRY(Buffer<Cf>::create(static_cast<ptrdiff_t>(HISTORY) + max_block));
    RateAdapter adapter(std::move(table), std::move(work), io_rate_hz, up, RATE_ADAPTER_RX_M[design], RATE_ADAPTER_FC_HZ[design], max_block);
    for (int32_t p = 0; p < up; p++)
        for (int32_t u = 0; u < TAPS; u++)
            adapter.m_table[static_cast<ptrdiff_t>(p) * TAPS + u] = static_cast<float>(adapter.prototype_tap(p + up * (TAPS - 1 - u)));
    return adapter;
}

double RateAdapter::prototype_tap(int32_t i) const {
    const double pi = 3.14159265358979323846;
    const double n_taps = static_cast<double>(TAPS) * static_cast<double>(m_up);
    const double n = static_cast<double>(i) - (n_taps - 1.0) / 2.0;
    const double x = 2.0 * m_fc * n;
    const double sinc = x == 0.0 ? 1.0 : std::sin(pi * x) / (pi * x);
    const double alpha = (n_taps - 1.0) / 2.0;
    const double r = (static_cast<double>(i) - alpha) / alpha;
    const double arg = 1.0 - r * r;
    const double kaiser = bessel_i0(RATE_ADAPTER_KAISER_BETA * std::sqrt(arg > 0.0 ? arg : 0.0)) / m_i0_beta;
    return 2.0 * m_fc * sinc * kaiser * static_cast<double>(m_up);
}

double RateAdapter::delay_seconds() const {
    return (static_cast<double>(TAPS) * m_up - 1.0) / 2.0 / (static_cast<double>(m_io_rate) * static_cast<double>(m_up));
}

int64_t RateAdapter::output_length(int64_t n_in) const { return (n_in * m_up + m_down - 1) / m_down; }

int32_t RateAdapter::block_capacity(int32_t n) const { return static_cast<int32_t>(output_length(n) + 1); }

void RateAdapter::reset() {
    m_work.fill_zero();
    m_n_in = 0;
    m_m_out = 0;
}

ErrorOr<int32_t> RateAdapter::advance(Span<const Cf> x, Span<Cf> out) {
    const int64_t n = x.size();
    if (n > m_max_block)
        return Error{ErrorCode::ABOVE_CAPACITY, String::format("RateAdapter::advance: block of %d samples above max_block %d", static_cast<int>(n), m_max_block)};
    const int64_t n_after = m_n_in + n;
    const int64_t produced = output_length(n_after) - m_m_out;   // outputs j with j M < n_after L, i.e. floor(j M / L) < n_after
    // impossible by construction (requirement on the BurstTransceiver): the caller carves out from block_capacity(max_block) at create time; the block size is a
    // device constant, not received data
    if (out.size() < produced)
        fatal("RateAdapter::advance: output span too small (carve it with block_capacity)");
    if (n > 0)
        memcpy(static_cast<void*>(m_work.data() + HISTORY), static_cast<const void*>(x.data()), static_cast<size_t>(n) * sizeof(Cf));
    if (produced > 0) {
        const int64_t t = m_m_out * m_down;   // up-rate time of the first new output
        const int64_t first = t / m_up;       // newest input of that output; m_work[0] is the input m_n_in - 15
        rate_adapter_fir(m_table.const_span(), m_up, m_down, static_cast<int32_t>(t % m_up), m_work.const_span().slice(first - m_n_in, m_work.size() - (first - m_n_in)),
                         out.slice(0, produced));
    }
    // history := the last 15 inputs of (old history + x)
    memmove(static_cast<void*>(m_work.data()), static_cast<const void*>(m_work.data() + n), static_cast<size_t>(HISTORY) * sizeof(Cf));
    m_n_in = n_after;
    m_m_out += produced;
    return static_cast<int32_t>(produced);
}

// floor(a / b) for b > 0 and any sign of a (C++ division truncates towards zero)
static int64_t floor_div(int64_t a, int64_t b) {
    const int64_t q = a / b;
    return (a % b != 0 && a < 0) ? q - 1 : q;
}

CoreSample RateAdapter::core_position(DeviceSample device) const {
    // ceil(i L / M) = -floor(-i L / M)
    return CoreSample(-floor_div(-device.index() * static_cast<int64_t>(m_up), static_cast<int64_t>(m_down)));
}

DeviceSample RateAdapter::device_position(CoreSample core) const {
    return DeviceSample(floor_div(core.index() * static_cast<int64_t>(m_down), static_cast<int64_t>(m_up)));
}

}  // namespace modem
