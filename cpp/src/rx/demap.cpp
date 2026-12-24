// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "rx/demap.h"

#include <cmath>

#include "base/check.h"
#include "base/error_or.h"
#include "base/span.h"
#include "fec/soft_status.h"

namespace modem {

namespace {

// modem/fec.py _axis(m): levels (2 idx - (L - 1)) / norm, norm = sqrt(2 (L^2 - 1) / 3), Gray label of level idx = idx ^ (idx >> 1), MSB first
void axis_levels(int32_t m, Span<float> level) {
    const int32_t count = 1 << m;
    const double norm = std::sqrt(2.0 * (static_cast<double>(count) * count - 1.0) / 3.0);
    for (int32_t i = 0; i < count; i++)
        level[i] = static_cast<float>(static_cast<double>(2 * i - (count - 1)) / norm);
}

}  // namespace

ErrorOr<SoftStatus> soft_demap(Span<const std::complex<float>> y, Span<const float> noise_var, int32_t bits_per_symbol, Span<float> llr) {
    if (bits_per_symbol != 2 && bits_per_symbol != 4 && bits_per_symbol != 6)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("soft_demap: bits per symbol %d is not 2, 4 or 6", bits_per_symbol)};
    const ptrdiff_t n = y.size();
    // impossible by construction: the callers gather symbols and noise variances in one loop and slice both with the same n (HEADER_SYMBOLS;
    // lay.symbols[cw])
    if (noise_var.size() != n && noise_var.size() != 1)
        fatal("soft_demap: noise variance count is neither n nor 1");
    // impossible by construction: the callers slice llr with symbols.size() * bits_per_symbol (payload) or hold HEADER_SYMBOLS * 2 =
    // HEADER_CODED_BITS (header)
    if (llr.size() != n * bits_per_symbol)
        fatal("soft_demap: output size is not n * bits per symbol");
    for (ptrdiff_t i = 0; i < noise_var.size(); i++)
        if (!(noise_var[i] > 0.0f) || !std::isfinite(noise_var[i])) {
            for (ptrdiff_t j = 0; j < llr.size(); j++)
                llr[j] = 0.0f;
            return SoftStatus::ERASED;
        }
    const int32_t m = bits_per_symbol / 2;
    const int32_t count = 1 << m;
    float level[8];
    axis_levels(m, Span<float>(level, 8));
    const bool single = noise_var.size() == 1;
    for (ptrdiff_t s = 0; s < n; s++) {
        const float nv = single ? noise_var[0] : noise_var[s];
        for (int32_t axis = 0; axis < 2; axis++) {
            const float c = axis == 0 ? y[s].real() : y[s].imag();
            float d2[8];
            for (int32_t k = 0; k < count; k++) {
                const float d = c - level[k];
                d2[k] = d * d;
            }
            for (int32_t i = 0; i < m; i++) {
                float min0 = INFINITY, min1 = INFINITY;
                for (int32_t k = 0; k < count; k++) {
                    const int32_t label_bit = ((k ^ (k >> 1)) >> (m - 1 - i)) & 1;
                    if (label_bit != 0)
                        min1 = d2[k] < min1 ? d2[k] : min1;
                    else
                        min0 = d2[k] < min0 ? d2[k] : min0;
                }
                llr[s * bits_per_symbol + axis * m + i] = (min1 - min0) / nv;
            }
        }
    }
    return SoftStatus::VALID;
}

}  // namespace modem
