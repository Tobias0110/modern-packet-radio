// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Codeword bit interleaver of ADR 0018 (modem/fec.py interleaver / interleave / deinterleave): tx[k] = coded[p[k]], p from a
// xorshift32 Fisher-Yates shuffle COMPUTED from n and the seed (no stored table). Rule 1 of the streaming-ready design: one call
// handles one codeword; the permutation is recomputed on each call into the scratch of the object, so nothing is carried from one
// call to the next (a cache per n would be an optimisation for later, decided after measurement).
#ifndef MODEM_FEC_INTERLEAVER_H
#define MODEM_FEC_INTERLEAVER_H

#include <cstdint>

#include "base/buffer.h"
#include "forward.h"

namespace modem {

// modem/fec.py interleaver(n): fills perm (n = perm.size() entries) with the permutation p. Error: n < 1 or n above 2^31 - 1.
ErrorOr<void> interleaver_permutation(Span<int32_t> perm);

class Interleaver {
public:
    // Scratch for codewords of up to max_bits coded bits (2 x (4000 + 6) = 8012 for the largest payload codeword).
    static ErrorOr<Interleaver> create(int32_t max_bits);
    Interleaver(Interleaver&& other);
    Interleaver(const Interleaver&) = delete;
    Interleaver& operator=(const Interleaver&) = delete;
    Interleaver& operator=(Interleaver&&) = delete;

    // modem/fec.py interleave(): out[k] = in[p[k]], n = in.size() bits (0 / 1 per byte). Error: n outside 1..max_bits.
    // out.size() != in.size() aborts (a programming error).
    ErrorOr<void> interleave_bits(Span<const uint8_t> in, Span<uint8_t> out);

    // modem/fec.py deinterleave(): out[p[k]] = in[k] for soft values (int8). Same errors.
    ErrorOr<void> deinterleave_soft(Span<const int8_t> in, Span<int8_t> out);

    int32_t max_bits() const { return static_cast<int32_t>(m_perm.size()); }

private:
    explicit Interleaver(Buffer<int32_t>&& perm);
    ErrorOr<Span<int32_t>> permutation_for(ptrdiff_t n, ptrdiff_t out_size);

    Buffer<int32_t> m_perm;   // scratch, max_bits entries
};

}  // namespace modem

#endif
