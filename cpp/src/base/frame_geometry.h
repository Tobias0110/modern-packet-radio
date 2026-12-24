// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Count functions of the frame geometry, `constexpr` (task 0087 A.4; cpp-style-guide.md 4.6: "conditions on constants alone are static_asserts, the counts
// they compare are computed by constexpr functions, shared ones in a header in the base directory"). The ONE definition of each formula: the run-time code
// (tx/pilots, rx/payload_decode, fec/puncture) calls these functions, and the static_asserts at the sites that depend on the constants of the header block
// (rx/demodulator, rx/refine, frame/header_block, rx/header_decode) evaluate the same functions at compile time.
// Language level: the module is built with -std=c++17 (cpp/build.py, native and cross). In C++17 a constexpr function may contain loops, local variables
// and `if`, and may call a non-constexpr function (fatal) on a branch that is not evaluated; it cannot use ErrorOr, String, Buffer, std::complex arithmetic
// or anything with a non-trivial destructor, so functions that return ErrorOr (n_symbols, payload_layout, puncture_pattern) cannot be evaluated here; the
// counts below take plain integers and arrays of constants instead.
#ifndef MODEM_BASE_FRAME_GEOMETRY_H
#define MODEM_BASE_FRAME_GEOMETRY_H

#include <cstddef>
#include <cstdint>

#include "base/check.h"
#include "base/span.h"

namespace modem {

// Symbols of a block with n_data data symbols and pilots: n_data + ceil(n_data / (spacing - 1)) + 1. spacing >= 2, n_data >= 0 (frame_v1.py pilot_block_length).
constexpr int32_t pilot_block_length(int32_t n_data, int32_t spacing) {
    MODULE_ASSERT(spacing >= 2 && n_data >= 0, "pilot_block_length: spacing below 2 or negative n_data");
    const int32_t blocks = (n_data + spacing - 2) / (spacing - 1);   // ceil(n_data / (spacing - 1))
    return n_data + blocks + 1;
}

// frame_v1.py pilot_mask() in closed form: true when position `index` of a block with n_data data symbols and the pilots of `spacing`
// (pilot_block_length(n_data, spacing) symbols) is a pilot. Used to strip the pilots without a mask table.
constexpr bool is_pilot_position(int32_t index, int32_t n_data, int32_t spacing) {
    MODULE_ASSERT(spacing >= 2 && n_data >= 0 && index >= 0, "is_pilot_position: arguments out of range");
    const int32_t blocks = (n_data + spacing - 2) / (spacing - 1);   // ceil(n_data / (spacing - 1)) pilots at 0, spacing, 2 spacing, ...
    return index == n_data + blocks || (index % spacing == 0 && index / spacing < blocks);
}

// Pilot positions among the first `block` positions of a block with n_data data symbols (a loop over is_pilot_position, 196 iterations for the header).
constexpr int32_t count_pilot_positions(int32_t block, int32_t n_data, int32_t spacing) {
    int32_t count = 0;
    for (int32_t i = 0; i < block; i++)
        count += is_pilot_position(i, n_data, spacing) ? 1 : 0;
    return count;
}

// Entries of the first `period` of a puncturing pattern that are set (the pattern is 0 / 1 per entry).
template <typename T>
constexpr int32_t count_set(Span<const T> pattern, int32_t period) {
    int32_t count = 0;
    for (int32_t i = 0; i < period; i++)
        count += pattern[i] != 0 ? 1 : 0;
    return count;
}

// Kept positions among n_full when a pattern of `period` entries with `kept_per_period` ones is repeated over them (np.resize, modem/fec.py puncture):
// whole periods times the ones of a period, plus the ones in the first n_full % period entries of the pattern.
template <typename T>
constexpr ptrdiff_t kept_count(ptrdiff_t n_full, int32_t period, int32_t kept_per_period, Span<const T> pattern) {
    ptrdiff_t kept = (n_full / period) * kept_per_period;
    for (ptrdiff_t i = 0; i < n_full % period; i++)
        kept += pattern[i];
    return kept;
}

}  // namespace modem

#endif
