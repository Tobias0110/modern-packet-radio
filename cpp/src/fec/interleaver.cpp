// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "fec/interleaver.h"

#include <utility>

#include "base/check.h"
#include "modem_constants.h"

namespace modem {

namespace {

// modem/fec.py _xorshift32 (shifts 13, 17, 5 from the generated constants), arithmetic modulo 2^32
uint32_t xorshift32(uint32_t x) {
    x ^= x << XORSHIFT32_SHIFTS[0];
    x ^= x >> XORSHIFT32_SHIFTS[1];
    x ^= x << XORSHIFT32_SHIFTS[2];
    return x;
}

}  // namespace

// modem/fec.py interleaver(n)
ErrorOr<void> interleaver_permutation(Span<int32_t> perm) {
    const ptrdiff_t n = perm.size();
    if (n < 1 || n > INT32_MAX)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("interleaver length %td outside 1..%d", n, INT32_MAX)};
    uint32_t state = INTERLEAVER_SEED + static_cast<uint32_t>(n);   // (SEED + n) mod 2^32
    if (state == 0)
        state = 1;
    for (int32_t i = 0; i < INTERLEAVER_WARMUP; i++)
        state = xorshift32(state);
    for (ptrdiff_t i = 0; i < n; i++)
        perm[i] = static_cast<int32_t>(i);
    for (ptrdiff_t i = n - 1; i >= 1; i--) {
        state = xorshift32(state);
        const ptrdiff_t j = static_cast<ptrdiff_t>(state % static_cast<uint32_t>(i + 1));
        const int32_t swap = perm[i];
        perm[i] = perm[j];
        perm[j] = swap;
    }
    return {};
}

ErrorOr<Interleaver> Interleaver::create(int32_t max_bits) {
    if (max_bits < 1)
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::format("Interleaver: max_bits %d must be at least 1", max_bits)};
    auto perm = TRY(Buffer<int32_t>::create(max_bits));
    return Interleaver(std::move(perm));
}

Interleaver::Interleaver(Buffer<int32_t>&& perm) : m_perm(std::move(perm)) {}

Interleaver::Interleaver(Interleaver&& other) : m_perm(std::move(other.m_perm)) {}

// computes p for n bits into the scratch and returns the n entries used
ErrorOr<Span<int32_t>> Interleaver::permutation_for(ptrdiff_t n, ptrdiff_t out_size) {
    if (n < 1 || n > m_perm.size())
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("interleaver: %td bits outside 1..%td", n, m_perm.size())};
    // impossible by construction: every caller slices the output with the same n as the input (n_tx of one coded_bits formula, or HEADER_CODED_BITS);
    // out[perm[k]] indexes by it
    if (out_size != n)
        fatal("Interleaver: output size differs from the input size");
    const Span<int32_t> perm = m_perm.slice(0, n);
    TRY(interleaver_permutation(perm));
    return perm;
}

// modem/fec.py interleave
ErrorOr<void> Interleaver::interleave_bits(Span<const uint8_t> in, Span<uint8_t> out) {
    const Span<int32_t> perm = TRY(permutation_for(in.size(), out.size()));
    for (ptrdiff_t k = 0; k < in.size(); k++)
        out[k] = in[perm[k]];
    return {};
}

// modem/fec.py deinterleave
ErrorOr<void> Interleaver::deinterleave_soft(Span<const int8_t> in, Span<int8_t> out) {
    const Span<int32_t> perm = TRY(permutation_for(in.size(), out.size()));
    for (ptrdiff_t k = 0; k < in.size(); k++)
        out[perm[k]] = in[k];
    return {};
}

}  // namespace modem
