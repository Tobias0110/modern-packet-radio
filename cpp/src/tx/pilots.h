// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Pilot symbols of frame v1 (sounder/frame_v1.py pilot_mask, pilot_values, insert_pilots): one pilot before data symbol 0, every
// `spacing` symbols after it, and one closing pilot; BPSK on the diagonal at the constellation's corner amplitude, signs from PRBS-9.
// Pure functions. Float type: float32.
#ifndef MODEM_TX_PILOTS_H
#define MODEM_TX_PILOTS_H

#include <complex>
#include <cstdint>

#include "base/frame_geometry.h"   // pilot_block_length(), constexpr since task 0087 A.4
#include "forward.h"

namespace modem {

// pilot_mask(): 1 at pilot positions, out.size() == pilot_block_length. Errors: spacing < 2, n_data < 0. A wrong size aborts (a programming error).
ErrorOr<void> pilot_mask(int32_t n_data, int32_t spacing, Span<uint8_t> out);

// pilot_values(n, bits_per_symbol): the first n pilot values: (1 - 2 prbs9[k mod 511]) x corner_amplitude x exp(j pi / 4).
// bits_per_symbol 2 / 4 / 6 (else an error).
ErrorOr<void> pilot_values(int32_t bits_per_symbol, Span<std::complex<float>> out);

// insert_pilots(data, bits_per_symbol, spacing): out.size() == pilot_block_length(data.size(), spacing); `data` and `out` must not
// overlap. Errors: spacing < 2, bits_per_symbol not 2 / 4 / 6. A wrong size aborts (a programming error).
ErrorOr<void> insert_pilots(Span<const std::complex<float>> data, int32_t bits_per_symbol, int32_t spacing, Span<std::complex<float>> out);

}  // namespace modem

#endif
