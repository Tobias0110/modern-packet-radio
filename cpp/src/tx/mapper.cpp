// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "tx/mapper.h"

#include <cmath>

#include "base/check.h"
#include "base/error_or.h"
#include "base/span.h"

namespace modem {

namespace {

bool valid_bits_per_symbol(int32_t bits_per_symbol) { return bits_per_symbol == 2 || bits_per_symbol == 4 || bits_per_symbol == 6; }

// sounder/qam.py _axis_levels(m): norm = sqrt(2 (L^2 - 1) / 3), L = 2^m
double axis_norm(int32_t m) {
    const double levels = static_cast<double>(1 << m);
    return std::sqrt(2.0 * (levels * levels - 1.0) / 3.0);
}

}  // namespace

double corner_amplitude(int32_t bits_per_symbol) {
    MODULE_ASSERT(valid_bits_per_symbol(bits_per_symbol), "corner_amplitude: bits_per_symbol is not 2, 4 or 6");
    const int32_t m = bits_per_symbol / 2;
    return std::sqrt(2.0) * static_cast<double>((1 << m) - 1) / axis_norm(m);
}

int32_t qam_symbol_count(int32_t n_bits, int32_t bits_per_symbol) { return (n_bits + bits_per_symbol - 1) / bits_per_symbol; }

ErrorOr<void> qam_map(Span<const uint8_t> bits, int32_t bits_per_symbol, Span<std::complex<float>> out) {
    if (!valid_bits_per_symbol(bits_per_symbol))
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("qam_map: bits per symbol %d is not 2, 4 or 6", bits_per_symbol)};
    const int32_t n_bits = static_cast<int32_t>(bits.size());
    // impossible by construction: every caller slices out with qam_symbol_count of the bits it passes (TX layout.symbols[i] / layout.coded[i]; header
    // constants; Demodulator sinr_header / sinr_payload slice one layout entry), the same formula as layout.symbols
    if (out.size() != qam_symbol_count(n_bits, bits_per_symbol))
        fatal("qam_map: output size is not qam_symbol_count(n_bits, bits per symbol)");
    const int32_t m = bits_per_symbol / 2;
    const int32_t levels = 1 << m;
    const double norm = axis_norm(m);
    float level[8];   // level[index] = (2 index - (L - 1)) / norm, index = Gray-decoded bits of one axis
    for (int32_t i = 0; i < levels; i++)
        level[i] = static_cast<float>(static_cast<double>(2 * i - (levels - 1)) / norm);
    for (ptrdiff_t s = 0; s < out.size(); s++) {
        int32_t index[2] = {0, 0};   // 0: I (first m bits), 1: Q (last m bits)
        for (int32_t axis = 0; axis < 2; axis++) {
            int32_t gray_prefix = 0;   // running XOR of the bits seen so far = the binary bit (np.bitwise_xor.accumulate)
            for (int32_t j = 0; j < m; j++) {
                const ptrdiff_t position = s * bits_per_symbol + axis * m + j;
                const uint8_t bit = position < n_bits ? bits[position] : 0;   // zero padding of the last symbol
                if (bit > 1)
                    return Error{ErrorCode::INVALID_BIT, String::format("qam_map: bit %td has the value %d", position, bit)};
                gray_prefix ^= bit;
                index[axis] = (index[axis] << 1) | gray_prefix;
            }
        }
        out[s] = std::complex<float>(level[index[0]], level[index[1]]);
    }
    return {};
}

}  // namespace modem
