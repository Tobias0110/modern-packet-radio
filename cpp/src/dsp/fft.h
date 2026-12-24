// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// FFT of a fixed size (task 0073 item 5b; replaces numpy.fft / scipy.fft in the receiver): complex float32, N a power of two from 2
// to 4096. The receiver uses 2048 (hypothesis ranking), 1024 (fine stage), 128 (coarse search, the many-row case) and 64 (idle gate);
// see review-package-0073.md section "RX front end: stage list". The plan (twiddles, bit-reversal table) is built in create(N);
// the transforms allocate nothing and keep no state between calls, so one Fft can be used for any number of calls (rule 1 of the
// streaming-ready design) and instances share nothing. The kernel (fft_kernel.h) is PFFFT (task 0074) for N >= 16 and the scalar
// radix-2 kernel for N = 2, 4, 8; the scalar kernel is also the reference of the tests.
//
// THREADS: PFFFT needs a work array, owned by the Fft and written by every transform, so ONE Fft MUST NOT RUN TWO TRANSFORMS AT THE
// SAME TIME: one Fft per thread (create one in each thread that needs it; the cost is a setup of N complex twiddles).
//
// Scaling = NumPy: forward() is unscaled (np.fft.fft), inverse() is divided by N (np.fft.ifft).
#ifndef MODEM_DSP_FFT_H
#define MODEM_DSP_FFT_H

#include <complex>
#include <cstdint>

#include "base/buffer.h"
#include "dsp/fft_kernel.h"
#include "forward.h"

namespace modem {

class Fft {
public:
    // Errors: n not a power of two or outside 2 .. FFT_MAX_SIZE.
    static ErrorOr<Fft> create(int32_t n);
    Fft(Fft&& other);
    ~Fft();
    Fft(const Fft&) = delete;
    Fft& operator=(const Fft&) = delete;
    Fft& operator=(Fft&&) = delete;

    int32_t size() const { return m_tables.n; }

    // The tables of the scalar reference kernel (and the PFFFT state), for tests that compare the kernels.
    const FftTables& tables() const { return m_tables; }

    // Bytes owned by this Fft: scalar tables (8 N), PFFFT setup (8 N), work and staging arrays (8 N each) from FFT_PFFFT_MIN_SIZE (task 0076: for the memory lines of the bench).
    ptrdiff_t memory_bytes() const;

    // np.fft.fft(x). in and out hold size() elements; out may be the same array as in (in place) but must not overlap it otherwise.
    // A wrong span size is a programming error (aborts).
    void forward(Span<const std::complex<float>> in, Span<std::complex<float>> out) const;

    // np.fft.ifft(x): the inverse transform divided by size().
    void inverse(Span<const std::complex<float>> in, Span<std::complex<float>> out) const;

    // np.fft.fft(x, n) with len(x) <= n: the input is zero-padded to size() (the preamble correlation: 64 values into 128 or 1024
    // bins). in.size() <= size(), out.size() == size(); out may be the same array as in only if in.size() == size().
    void forward_zero_padded(Span<const std::complex<float>> in, Span<std::complex<float>> out) const;

private:
    Fft(FftTables tables, Buffer<std::complex<float>>&& twiddle, Buffer<int32_t>&& bit_reverse, Buffer<float>&& work, Buffer<float>&& stage);

    FftTables m_tables;
    Buffer<std::complex<float>> m_twiddle;
    Buffer<int32_t> m_bit_reverse;
    Buffer<float> m_work;    // PFFFT scratch, 2 N floats (empty below FFT_PFFFT_MIN_SIZE)
    Buffer<float> m_stage;   // PFFFT staging for unaligned input / output, 2 N floats
};

}  // namespace modem

#endif
