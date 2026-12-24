// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "tx/pilots.h"

#include <cmath>

#include "base/check.h"
#include "base/error_or.h"
#include "modem_constants.h"
#include "tx/mapper.h"

namespace modem {

namespace {

// sounder/coding.py _lfsr(9, 5, n): Fibonacci LFSR x^9 + x^5 + 1, seed all ones. One period (PRBS9_PERIOD bits) is a constant table computed at
// compile time from the generated PRBS9_ORDER / PRBS9_TAP (style guide 3.4: a constexpr table, nothing built at run time, shared read-only).
// The sequence is periodic, so index k means bit k mod PRBS9_PERIOD.
struct Prbs9Table {
    uint8_t bits[PRBS9_PERIOD];
    constexpr Prbs9Table() : bits() {
        uint32_t state = (1u << PRBS9_ORDER) - 1u;
        for (int32_t i = 0; i < PRBS9_PERIOD; i++) {
            const uint32_t b = ((state >> (PRBS9_ORDER - 1)) ^ (state >> (PRBS9_TAP - 1))) & 1u;
            bits[i] = static_cast<uint8_t>(b);
            state = ((state << 1) | b) & ((1u << PRBS9_ORDER) - 1u);
        }
    }
};
constexpr Prbs9Table PRBS9_TABLE;

// Hands out the sequence bit by bit from the start (a cursor, nothing carried between calls).
class Prbs9 {
public:
    uint32_t next_bit() {
        const uint32_t b = PRBS9_TABLE.bits[m_index];
        m_index = (m_index + 1 == PRBS9_PERIOD) ? 0 : m_index + 1;
        return b;
    }

private:
    int32_t m_index = 0;
};

bool valid_bits_per_symbol(int32_t bits_per_symbol) { return bits_per_symbol == 2 || bits_per_symbol == 4 || bits_per_symbol == 6; }

// corner x exp(j pi / 4) = corner x (cos, sin) of 45 degrees: both components are equal in exact arithmetic
double pilot_component(int32_t bits_per_symbol) { return corner_amplitude(bits_per_symbol) * std::sqrt(0.5); }

std::complex<float> pilot_symbol(Prbs9& prbs, double component) {
    const double sign = prbs.next_bit() != 0 ? -1.0 : 1.0;   // 1 - 2 bit
    return std::complex<float>(static_cast<float>(sign * component), static_cast<float>(sign * component));
}

}  // namespace

ErrorOr<void> pilot_mask(int32_t n_data, int32_t spacing, Span<uint8_t> out) {
    if (spacing < 2 || n_data < 0)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("pilot_mask: spacing %d (at least 2) and n_data %d (not negative)", spacing, n_data)};
    const int32_t length = pilot_block_length(n_data, spacing);
    // impossible by construction: the only caller (Refiner::create) passes a buffer of HEADER_SYMBOLS_WITH_PILOTS =
    // pilot_block_length(HEADER_SYMBOLS, PILOT_SPACING) positions
    if (out.size() != length)
        fatal("pilot_mask: output size is not pilot_block_length(n_data, spacing)");
    const int32_t blocks = length - n_data - 1;
    for (int32_t i = 0; i < length; i++)
        out[i] = 0;
    for (int32_t i = 0; i < blocks; i++)
        out[i * spacing] = 1;
    out[length - 1] = 1;
    return {};
}

ErrorOr<void> pilot_values(int32_t bits_per_symbol, Span<std::complex<float>> out) {
    if (!valid_bits_per_symbol(bits_per_symbol))
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("pilot_values: bits per symbol %d is not 2, 4 or 6", bits_per_symbol)};
    const double component = pilot_component(bits_per_symbol);
    Prbs9 prbs;
    for (ptrdiff_t k = 0; k < out.size(); k++)
        out[k] = pilot_symbol(prbs, component);
    return {};
}

ErrorOr<void> insert_pilots(Span<const std::complex<float>> data, int32_t bits_per_symbol, int32_t spacing, Span<std::complex<float>> out) {
    if (spacing < 2)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("insert_pilots: spacing %d below 2", spacing)};
    const int32_t n_data = static_cast<int32_t>(data.size());
    const int32_t length = pilot_block_length(n_data, spacing);
    // impossible by construction: callers slice out with pilot_block_length(n_data, spacing) of the data span they pass (TX segments;
    // Demodulator::sinr_header with the constants, sinr_payload with block = pilot_block_length(layout.n_data, PILOT_SPACING) of the same
    // payload_layout)
    if (out.size() != length)
        fatal("insert_pilots: output size is not pilot_block_length(n_data, spacing)");
    const int32_t blocks = length - n_data - 1;
    if (!valid_bits_per_symbol(bits_per_symbol))
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("insert_pilots: bits per symbol %d is not 2, 4 or 6", bits_per_symbol)};
    // the pilot values are the first `blocks + 1` of the PRBS-9 sequence; they go in place, data fills the other positions in order
    const double component = pilot_component(bits_per_symbol);
    Prbs9 prbs;
    int32_t next_data = 0;
    int32_t pilots_written = 0;
    for (int32_t i = 0; i < length; i++) {
        const bool is_pilot = (i == length - 1) || (i % spacing == 0 && i / spacing < blocks);
        if (is_pilot) {
            out[i] = pilot_symbol(prbs, component);
            pilots_written++;
        } else {
            out[i] = data[next_data++];
        }
    }
    MODULE_ASSERT(next_data == n_data && pilots_written == blocks + 1, "insert_pilots: pilot positions disagree with pilot_mask");
    return {};
}

}  // namespace modem
