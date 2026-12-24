// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "dsp/fft_bank.h"

#include <cmath>
#include <utility>

#include "base/check.h"
#include "base/string.h"

namespace modem {

typedef std::complex<float> Cf;

namespace {

int32_t log2_up(int32_t n) {
    int32_t bits = 0;
    while ((static_cast<int64_t>(1) << bits) < n)
        bits++;
    return bits;
}

bool is_pffft(uint32_t mask, int32_t lg) { return ((mask >> lg) & 1u) != 0; }

bool any_pffft(uint32_t mask, int32_t lowest, int32_t top) {
    for (int32_t lg = lowest; lg <= top; lg++)
        if (is_pffft(mask, lg))
            return true;
    return false;
}

}  // namespace

FftBank::FftBank(Buffer<float>&& work, Buffer<Cf>&& twiddle, Buffer<int32_t>&& reverse, ptrdiff_t bytes)
    : m_work(std::move(work)), m_twiddle(std::move(twiddle)), m_reverse(std::move(reverse)), m_tables(), m_bytes(bytes) {}

FftBank::FftBank(FftBank&& other)
    : m_work(std::move(other.m_work)), m_twiddle(std::move(other.m_twiddle)), m_reverse(std::move(other.m_reverse)), m_tables(), m_bytes(other.m_bytes) {
    for (int32_t lg = 0; lg <= MAX_LOG2; lg++) {   // the PFFFT setups move with the tables
        m_tables[lg] = other.m_tables[lg];
        other.m_tables[lg].pffft_setup.clear();
    }
    // the table pointers into the buffers stay valid: moving a Buffer keeps its memory
}

FftBank::~FftBank() {
    for (int32_t lg = 0; lg <= MAX_LOG2; lg++)
        if (!m_tables[lg].pffft_setup.is_null())
            fft_pffft_destroy_setup(m_tables[lg].pffft_setup.get());
}

ptrdiff_t FftBank::memory_bytes_for(int32_t n_max, uint32_t pffft_mask) {
    if (n_max < (1 << MIN_LOG2) || n_max > (1 << MAX_LOG2))
        return 0;
    const int32_t top = log2_up(n_max);
    ptrdiff_t bytes = any_pffft(pffft_mask, MIN_LOG2, top) ? 8 * (static_cast<ptrdiff_t>(1) << top) : 0;   // shared work, 2 N floats
    for (int32_t lg = MIN_LOG2; lg <= top; lg++) {
        const ptrdiff_t n = static_cast<ptrdiff_t>(1) << lg;
        bytes += 8 * n;   // PFFFT setup: 8 N bytes; scalar tables: N / 2 complex twiddles (4 N) + N int32 bit reversal (4 N): the same
    }
    return bytes;
}

ErrorOr<FftBank> FftBank::create(int32_t n_max, uint32_t pffft_mask) {
    if (n_max > (1 << MAX_LOG2))
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::format("FftBank: size %d above %d", n_max, 1 << MAX_LOG2)};
    const bool empty = n_max < (1 << MIN_LOG2);
    const int32_t top = empty ? MIN_LOG2 - 1 : log2_up(n_max);
    ptrdiff_t tw_total = 0, rev_total = 0;
    for (int32_t lg = MIN_LOG2; lg <= top; lg++)
        if (!is_pffft(pffft_mask, lg)) {
            tw_total += (static_cast<ptrdiff_t>(1) << lg) / 2;
            rev_total += static_cast<ptrdiff_t>(1) << lg;
        }
    auto work = TRY(Buffer<float>::create(!empty && any_pffft(pffft_mask, MIN_LOG2, top) ? 2 * (static_cast<ptrdiff_t>(1) << top) : 0));
    auto tw_table = TRY(Buffer<Cf>::create(tw_total));
    auto rev_table = TRY(Buffer<int32_t>::create(rev_total));
    FftBank bank(std::move(work), std::move(tw_table), std::move(rev_table), memory_bytes_for(n_max, pffft_mask));
    ptrdiff_t tw = 0, rev = 0;
    for (int32_t lg = MIN_LOG2; lg <= top; lg++) {
        const int32_t n = 1 << lg;
        const NonNull<FftTables> t(bank.m_tables[lg]);
        t->n = n;
        if (is_pffft(pffft_mask, lg)) {
            t->pffft_setup = fft_pffft_new_setup(n);   // allocates (malloc inside PFFFT), freed by ~FftBank
            if (t->pffft_setup.is_null())
                return Error{ErrorCode::NOT_SUPPORTED, String::format("FftBank: PFFFT does not accept size %d", n)};
            t->pffft_work = bank.m_work.span();
            continue;
        }
        const Span<Cf> w = bank.m_twiddle.slice(tw, n / 2);
        const Span<int32_t> r = bank.m_reverse.slice(rev, n);
        const double two_pi = 6.283185307179586476925286766559;
        for (int32_t k = 0; k < n / 2; k++) {   // the tables as Fft::create builds them
            const double angle = -two_pi * static_cast<double>(k) / static_cast<double>(n);
            w[k] = Cf(static_cast<float>(std::cos(angle)), static_cast<float>(std::sin(angle)));
        }
        for (int32_t i = 0; i < n; i++) {
            int32_t j = 0;
            for (int32_t b = 0; b < lg; b++)
                if ((i >> b) & 1)
                    j |= 1 << (lg - 1 - b);
            r[i] = j;
        }
        t->twiddle = w;
        t->bit_reverse = r;
        tw += n / 2;
        rev += n;
    }
    return bank;
}

bool FftBank::has_size(int32_t n) const {
    if (n < (1 << MIN_LOG2) || n > (1 << MAX_LOG2) || (n & (n - 1)) != 0)
        return false;
    return m_tables[log2_up(n)].n == n;
}

bool FftBank::uses_pffft(int32_t n) const { return has_size(n) && !m_tables[log2_up(n)].pffft_setup.is_null(); }

void FftBank::forward(int32_t n, Span<Cf> data) const {
    MODULE_ASSERT(has_size(n), "FftBank::forward: size is not in the bank");
    fft_transform(m_tables[log2_up(n)], data, data, false);
}

}  // namespace modem
