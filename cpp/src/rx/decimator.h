// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Search decimator of burst search v2 (analysis/rx_v1_search.py decimator_taps, decimate, Decimator): 4:1, 81 taps, 226.4 -> 56.6 kS/s.
// z[m] = sum_k h[k] y[4 m + 40 - k] (zeros outside the stream), sample m at input index 4 m. float32 samples and taps (taps computed in
// double at create from the scipy firwin recipe: sinc x Kaiser(5.0), unit DC gain).
//
// Two forms of one computation (rule 2 of the streaming-ready design): decimate() on a whole array (the specification, as
// rx_v1_search.decimate), and advance() on consecutive blocks with 80 samples of history and absolute counters, which gives the
// same samples as soon as the input 4 m + 40 has arrived. A test checks that any split of the input gives the same output.
#ifndef MODEM_RX_DECIMATOR_H
#define MODEM_RX_DECIMATOR_H

#include <complex>
#include <cstdint>

#include "base/buffer.h"
#include "forward.h"

namespace modem {

static constexpr int32_t DECIMATOR_FACTOR = 4;
static constexpr int32_t DECIMATOR_TAPS = 81;
static constexpr int32_t DECIMATOR_DELAY = 40;   // taps centre: input 4 m + 40 is the newest input of output m

// rx_v1_search.decimator_taps(): firwin(81, 1 / 4, window=("kaiser", 5.0)). out.size() == 81.
void decimator_taps(Span<float> out);

// Number of outputs of a whole-array decimation of n_in samples: ceil(n_in / 4).
int32_t decimated_length(int32_t n_in);

class Decimator {
public:
    static ErrorOr<Decimator> create();
    Decimator(Decimator&& other);
    Decimator(const Decimator&) = delete;
    Decimator& operator=(const Decimator&) = delete;
    Decimator& operator=(Decimator&&) = delete;

    // rx_v1_search.decimate(y): whole array, zeros outside; out.size() == decimated_length(y.size()). No state is read or changed.
    void decimate(Span<const std::complex<float>> y, Span<std::complex<float>> out) const;

    // rx_v1_search.Decimator.process(x): consumes the next block, writes the outputs that became complete (capacity
    // (x.size() + 3) / 4 + 1 suffices) and returns their number. State: the last 80 inputs and the counters n_in, m_out.
    int32_t advance(Span<const std::complex<float>> x, Span<std::complex<float>> out);

    int64_t input_count() const { return m_n_in; }     // input samples consumed
    int64_t output_count() const { return m_m_out; }   // next output index

    // Restores the state of a stream start (80 zeros of history, counters 0).
    void reset();

private:
    Decimator(Buffer<float>&& taps, Buffer<std::complex<float>>&& history);
    Buffer<float> m_taps;
    Buffer<std::complex<float>> m_history;   // last 80 inputs, zeros before the stream
    int64_t m_n_in;
    int64_t m_m_out;
};

}  // namespace modem

#endif
