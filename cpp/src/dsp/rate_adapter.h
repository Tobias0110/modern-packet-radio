// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// RX rate adapter (task 0075 item 2b): device rate -> core rate 226.4 kS/s as a polyphase FIR with 16 taps per phase, exactly the design of
// analysis/rate_adapter_0063.py adapter(x, "rx", taps = 16, rt = Rates(io_rate, fc_hz)): zero-stuffing by L, a Kaiser-windowed sinc prototype of
// 16 x L taps at the up rate io x L (h[i] = 2 fc sinc(2 fc n) kaiser(i, beta) L, n = i - (16 L - 1) / 2, fc = cut-off / (io x L), beta 9), every M-th
// sample. Rates and designs (RATE_ADAPTER_* of the generated constants, chosen in analysis/results/rate_adapter_0067/report.md):
//   192 kS/s  L / M = 283 / 240, cut-off 58 kHz     150 kS/s  566 / 375, 52 kHz     200 kS/s  283 / 250, 52 kHz
// The output is the causal stream of upfirdn: output j sits at the up-rate time j M and needs the input up to floor(j M / L); the group delay of
// (16 L - 1) / 2 up-rate samples is not removed. After n input samples exactly ceil(n L / M) outputs exist (the Python function returns
// n L / M of them for n a multiple of M; the rest of the tail needs no extra call: the adapter has no finish()).
//
// float32 samples and tables (the prototype is computed in double and rounded once). State + advance (streaming-ready design): advance() takes
// blocks of any size <= max_block; any split of the input gives bit-identical output (each output is the same ordered 16-term sum).
#ifndef MODEM_DSP_RATE_ADAPTER_H
#define MODEM_DSP_RATE_ADAPTER_H

#include <complex>
#include <cstdint>

#include "base/buffer.h"
#include "base/span.h"
#include "forward.h"

namespace modem {

class RateAdapter {
public:
    // io_rate_hz: 192000, 150000 or 200000 (else an error); max_block: the largest block advance() accepts (>= 1, else an error).
    static ErrorOr<RateAdapter> create(int32_t io_rate_hz, int32_t max_block);
    RateAdapter(RateAdapter&& other);
    RateAdapter(const RateAdapter&) = delete;
    RateAdapter& operator=(const RateAdapter&) = delete;
    RateAdapter& operator=(RateAdapter&&) = delete;

    // Consumes the next block (x.size() <= max_block, else an error) and writes the outputs that became complete; returns their number
    // (out.size() >= that number, at most block_capacity(x.size()); a smaller span aborts, a programming error).
    ErrorOr<int32_t> advance(Span<const std::complex<float>> x, Span<std::complex<float>> out);

    // Output capacity that advance() needs for a block of n samples: ceil(n L / M) + 1.
    int32_t block_capacity(int32_t n) const;

    // Number of outputs after n input samples in total: ceil(n L / M).
    int64_t output_length(int64_t n_in) const;

    // Zero history, counters 0 (a stream start).
    void reset();

    int32_t io_rate_hz() const { return m_io_rate; }
    int32_t up() const { return m_up; }       // L
    int32_t down() const { return m_down; }   // M
    int64_t input_count() const { return m_n_in; }
    int64_t output_count() const { return m_m_out; }
    double delay_seconds() const;             // (16 L - 1) / 2 up-rate samples (rate_adapter_0063.py delay_s)

    // The one conversion of sample positions between the two clocks (style guide 3.8 section 5.11, task 0095 D.2): through the ratio L / M of this
    // adapter, which follows from its io rate (a setting of the hardware profile, never a constant). Device sample i sits at the up-rate time i L,
    // core sample j at j M (the timing of advance()); the filter's group delay (delay_seconds()) is not part of the mapping: it is a property of the
    // signal, not of the clocks. core_position(i) = ceil(i L / M), the first core sample at or after device sample i; device_position(j) =
    // floor(j M / L), the last device sample at or before core sample j. Because L > M (the core rate is above every device rate), the round trip
    // device -> core -> device gives i back exactly; core -> device -> core gives j' <= j with j - j' < L / M. Negative positions round the same
    // way. Exact int64 arithmetic for |position| below 2^63 / L (about 2.5 x 10^5 years at the core rate).
    CoreSample core_position(DeviceSample device) const;
    DeviceSample device_position(CoreSample core) const;

    // Prototype tap i of 0 .. 16 L - 1 in double (including the gain L): the definition the table is made from (for tests).
    double prototype_tap(int32_t i) const;
    // The phase table: phase p, tap u (in the order of the data) = prototype_tap(p + L x (15 - u)) as float32; up x 16 values.
    Span<const float> table() const { return m_table.const_span(); }

private:
    RateAdapter(Buffer<float>&& table, Buffer<std::complex<float>>&& work, int32_t io_rate, int32_t up, int32_t down, double fc_hz, int32_t max_block);

    Buffer<float> m_table;
    Buffer<std::complex<float>> m_work;   // [0, 15): history; [15, ...): the block
    int32_t m_io_rate;
    int32_t m_up;
    int32_t m_down;
    double m_fc;           // cut-off in cycles per up-rate sample
    double m_i0_beta;      // I0(beta) of the Kaiser window
    int32_t m_max_block;
    int64_t m_n_in;
    int64_t m_m_out;
};

}  // namespace modem

#endif
