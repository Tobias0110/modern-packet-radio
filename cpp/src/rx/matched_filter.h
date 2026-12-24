// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Matched filter of the demodulator by fast convolution (task 0075 item 3e). The plain RRC (129 / 257 / 513 taps at 8 / 16 / 32 samples per symbol)
// is applied to the derotated window by overlap-save with one FFT size per tap count; the spectrum of the taps is computed once in create().
//   out[i] = sum_t h[taps - 1 - t] x[i + t]     (i = 0 .. block_outputs() - 1; the window x has window() = fft_size samples)
// This is np.convolve(x, h)[taps - 1 + i], i.e. one block of scipy.signal.fftconvolve(..., "same") shifted by half = taps / 2 against the input window.
// SPECIFICATION: mf_direct() below is the plain sum (double accumulation, float taps, double input) that the demodulator used before this item;
// the FFT form is the production code and is tested against it (float32 transforms: error of the order of 1e-6 of the RMS of the block, see
// matched_filter.test.cpp). Streaming: one call per block, the object keeps no state between calls; any number of calls with any `count` of
// outputs up to block_outputs(). Nothing is allocated after create(). ONE MatchedFilter MUST NOT RUN TWO BLOCKS AT THE SAME TIME (it owns its
// work buffer and an Fft, see fft.h).
#ifndef MODEM_RX_MATCHED_FILTER_H
#define MODEM_RX_MATCHED_FILTER_H

#include <complex>
#include <cstdint>

#include "base/buffer.h"
#include "base/span.h"
#include "dsp/fft.h"
#include "forward.h"

namespace modem {

class MatchedFilter {
public:
    // Errors: fft_size not a power of two in 16 .. FFT_MAX_SIZE, fft_size < 2 x taps, out of memory.
    static ErrorOr<MatchedFilter> create(Span<const float> taps, int32_t fft_size);
    MatchedFilter(MatchedFilter&& other);
    MatchedFilter(const MatchedFilter&) = delete;
    MatchedFilter& operator=(const MatchedFilter&) = delete;
    MatchedFilter& operator=(MatchedFilter&&) = delete;

    int32_t taps() const { return m_taps; }
    int32_t window() const { return m_n; }                          // input samples of one block
    int32_t block_outputs() const { return m_n - m_taps + 1; }      // outputs of one block
    // The input window of the next run(): window() values, written by the caller (positions >= count + taps - 1 are not read for the outputs and may be 0).
    Span<std::complex<float>> input() { return m_x.span(); }
    // One block: the first out.size() (1 .. block_outputs()) outputs of the window in input() go to out. The window is overwritten.
    void run(Span<std::complex<float>> out);

private:
    MatchedFilter(Fft&& fft, Buffer<std::complex<float>>&& spectrum, Buffer<std::complex<float>>&& x, int32_t taps, int32_t n);

    Fft m_fft;
    Buffer<std::complex<float>> m_h;   // FFT of the zero-padded taps
    Buffer<std::complex<float>> m_x;   // window / spectrum / result (in place)
    int32_t m_taps, m_n;
};

// The specification: outputs 0 .. out.size() - 1 of the plain sum over x_re / x_im (out.size() + taps - 1 values each), double accumulation, float32 result.
void mf_direct(Span<const float> taps, Span<const double> x_re, Span<const double> x_im, Span<std::complex<float>> out);

}  // namespace modem

#endif
