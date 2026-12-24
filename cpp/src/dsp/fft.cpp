// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "dsp/fft.h"

#include <cmath>
#include <cstring>
#include <utility>

#include "base/check.h"
#include "base/string.h"

namespace modem {

typedef std::complex<float> Cf;

Fft::Fft(FftTables tables, Buffer<Cf>&& twiddle, Buffer<int32_t>&& bit_reverse, Buffer<float>&& work, Buffer<float>&& stage)
    : m_tables(tables), m_twiddle(std::move(twiddle)), m_bit_reverse(std::move(bit_reverse)), m_work(std::move(work)), m_stage(std::move(stage)) {
    m_tables.twiddle = m_twiddle.const_span();
    m_tables.bit_reverse = m_bit_reverse.const_span();
    m_tables.pffft_work = m_work.span();
    m_tables.pffft_stage = m_stage.span();
}

Fft::Fft(Fft&& other)
    : m_tables(other.m_tables), m_twiddle(std::move(other.m_twiddle)), m_bit_reverse(std::move(other.m_bit_reverse)),
      m_work(std::move(other.m_work)), m_stage(std::move(other.m_stage)) {
    m_tables.twiddle = m_twiddle.const_span();
    m_tables.bit_reverse = m_bit_reverse.const_span();
    m_tables.pffft_work = m_work.span();
    m_tables.pffft_stage = m_stage.span();
    other.m_tables.pffft_setup.clear();   // the setup moves with the tables
}

Fft::~Fft() {
    if (!m_tables.pffft_setup.is_null())
        fft_pffft_destroy_setup(m_tables.pffft_setup.get());
}

ErrorOr<Fft> Fft::create(int32_t n) {
    if (n < 2 || n > FFT_MAX_SIZE || (n & (n - 1)) != 0)
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::format("Fft: size %d is not a power of two in 2 .. %d", n, FFT_MAX_SIZE)};
    Buffer<Cf> w = TRY(Buffer<Cf>::create(n / 2));
    Buffer<int32_t> r = TRY(Buffer<int32_t>::create(n));
    const double two_pi = 6.283185307179586476925286766559;
    for (int32_t k = 0; k < n / 2; k++) {
        const double angle = -two_pi * static_cast<double>(k) / static_cast<double>(n);
        w[k] = Cf(static_cast<float>(std::cos(angle)), static_cast<float>(std::sin(angle)));
    }
    int32_t bits = 0;
    while ((1 << bits) < n)
        bits++;
    for (int32_t i = 0; i < n; i++) {
        int32_t j = 0;
        for (int32_t b = 0; b < bits; b++)
            if ((i >> b) & 1)
                j |= 1 << (bits - 1 - b);
        r[i] = j;
    }
    FftTables tables;
    tables.n = n;
    const ptrdiff_t scratch = n >= FFT_PFFFT_MIN_SIZE ? 2 * static_cast<ptrdiff_t>(n) : 0;   // empty (no allocation) below PFFFT's sizes
    Buffer<float> work = TRY(Buffer<float>::create(scratch));
    Buffer<float> stage = TRY(Buffer<float>::create(scratch));
    if (n >= FFT_PFFFT_MIN_SIZE) {
        tables.pffft_setup = fft_pffft_new_setup(n);   // allocates (malloc inside PFFFT), freed by ~Fft
        if (tables.pffft_setup.is_null())
            return Error{ErrorCode::NOT_SUPPORTED, String::format("Fft: PFFFT does not accept size %d", n)};
    }
    return Fft(tables, std::move(w), std::move(r), std::move(work), std::move(stage));
}

ptrdiff_t Fft::memory_bytes() const {
    return m_twiddle.size() * static_cast<ptrdiff_t>(sizeof(Cf)) + m_bit_reverse.size() * static_cast<ptrdiff_t>(sizeof(int32_t)) +
           (m_work.size() + m_stage.size()) * static_cast<ptrdiff_t>(sizeof(float)) + (!m_tables.pffft_setup.is_null() ? 8 * static_cast<ptrdiff_t>(m_tables.n) : 0);
}

void Fft::forward(Span<const Cf> in, Span<Cf> out) const {
    if (in.size() != m_tables.n || out.size() != m_tables.n)
        fatal("Fft::forward: span size is not the transform size");
    fft_transform(m_tables, in, out, false);
}

void Fft::inverse(Span<const Cf> in, Span<Cf> out) const {
    if (in.size() != m_tables.n || out.size() != m_tables.n)
        fatal("Fft::inverse: span size is not the transform size");
    fft_transform(m_tables, in, out, true);
    const float scale = 1.0f / static_cast<float>(m_tables.n);
    float* a = reinterpret_cast<float*>(out.data());
    for (int32_t i = 0; i < 2 * m_tables.n; i++)
        a[i] *= scale;
}

void Fft::forward_zero_padded(Span<const Cf> in, Span<Cf> out) const {
    if (in.size() > m_tables.n || out.size() != m_tables.n)
        fatal("Fft::forward_zero_padded: input longer than the transform or output of the wrong size");
    if (in.data() == out.data() && in.size() != m_tables.n)
        fatal("Fft::forward_zero_padded: in place needs a full-size input");
    if (in.data() != out.data() && in.size() > 0)
        memcpy(out.data(), in.data(), static_cast<size_t>(in.size()) * sizeof(Cf));
    for (ptrdiff_t i = in.size(); i < m_tables.n; i++)
        out[i] = Cf(0.0f, 0.0f);
    fft_transform(m_tables, out, out, false);
}

}  // namespace modem
