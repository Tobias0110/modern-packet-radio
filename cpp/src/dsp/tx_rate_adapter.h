// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// TX rate adapter: core rate 226.4 kS/s -> device rate (task 0096 A; moved from the tools' `Resampler` proxy of rx_chain.h, unchanged in arithmetic).
// Output n sits at the up-rate time n M, y[n] = sum_{m < 16} x[i0 - m] h[p + L m], i0 = n M / L, p = n M - i0 L; the prototype is the one of the RX adapter
// (cut-off, Kaiser beta 9, 16 L taps, gain L), L / M = device rate / core rate in lowest terms. Scalar, bounds checked at the edges only. One burst is
// resampled as a whole from phase 0 (`first` = 0): the layer places the result at its device sample; a continuous TX stream adapter with its own phase
// is the product's later design (porting guide 7) and is not this class.
#ifndef MODEM_DSP_TX_RATE_ADAPTER_H
#define MODEM_DSP_TX_RATE_ADAPTER_H

#include <complex>
#include <cstdint>

#include "base/buffer.h"
#include "base/span.h"
#include "forward.h"

namespace modem {

class TxRateAdapter {
public:
    // io_rate_hz: 192000, 150000 or 200000 (the designs of the RX adapter; else an error): L = RATE_ADAPTER_RX_M, M = RATE_ADAPTER_RX_L of that rate.
    static ErrorOr<TxRateAdapter> create(int32_t io_rate_hz);
    // Explicit design: up / down in lowest terms for `device rate / core rate`, cutoff_hz of the prototype (a1_bench's probe adapter). up, down >= 1.
    static ErrorOr<TxRateAdapter> create(int32_t up, int32_t down, double cutoff_hz);
    TxRateAdapter(TxRateAdapter&& other);
    TxRateAdapter(const TxRateAdapter&) = delete;
    TxRateAdapter& operator=(const TxRateAdapter&) = delete;
    TxRateAdapter& operator=(TxRateAdapter&&) = delete;

    // Outputs first .. first + out.size() - 1 of the device stream of the input x.
    void resample(Span<const std::complex<float>> x, int64_t first, Span<std::complex<float>> out) const;
    // Output length for n_in input samples (a capacity: ceil(n_in L / M) + 8).
    int64_t output_length(int64_t n_in) const;
    int32_t up() const { return m_up; }
    int32_t down() const { return m_down; }

private:
    TxRateAdapter(Buffer<float>&& table, int32_t up, int32_t down);

    Buffer<float> m_table;   // L x 16
    int32_t m_up;
    int32_t m_down;
};

}  // namespace modem

#endif
