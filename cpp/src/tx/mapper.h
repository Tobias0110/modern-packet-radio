// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Gray-coded square QAM mapper of frame v1 (sounder/qam.py qam_map, corner_amplitude; modem/fec.py qam_map with its zero padding).
// Unit average energy; the first half of the bits of a symbol gives I, the second half Q, MSB first, Gray decoded per axis.
// Pure functions on plain data, no state. Float type: float32 (levels computed in double, stored as float: error below 6e-8 per value).
#ifndef MODEM_TX_MAPPER_H
#define MODEM_TX_MAPPER_H

#include <complex>
#include <cstdint>

#include "forward.h"

namespace modem {

// sounder/qam.py corner_amplitude(): magnitude of the constellation corner point, bits_per_symbol 2 / 4 / 6 (4 / 16 / 64-QAM):
// sqrt(2) x (L - 1) / norm, L = 2^(bits_per_symbol / 2). Programming error (abort in debug builds) for another value.
double corner_amplitude(int32_t bits_per_symbol);

// Number of symbols of n_bits bits: ceil(n_bits / bits_per_symbol) (modem/fec.py qam_map pads the tail with zero bits).
int32_t qam_symbol_count(int32_t n_bits, int32_t bits_per_symbol);

// modem/fec.py qam_map(): bits (0 / 1 per byte) -> symbols; the last symbol is completed with zero bits.
// Errors: bits_per_symbol not 2 / 4 / 6, a bit above 1. out.size() != qam_symbol_count aborts (a programming error).
ErrorOr<void> qam_map(Span<const uint8_t> bits, int32_t bits_per_symbol, Span<std::complex<float>> out);

}  // namespace modem

#endif
