// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "tx/sequences.h"

#include <cmath>

#include "base/check.h"
#include "base/error_or.h"
#include "base/span.h"
#include "modem_constants.h"

namespace modem {

namespace {
constexpr double TWO_PI = 6.283185307179586476925286766559;
}

ErrorOr<void> frank(int32_t m, Span<std::complex<float>> out) {
    if (m < 1)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("frank: order %d below 1", m)};
    // impossible by construction: every caller passes PREAMBLE_LEN = FRANK_M^2 or TRAIN_LEN = TRAINING_FRANK_M^2 symbols for a constant order
    // (generated constants)
    if (out.size() != static_cast<ptrdiff_t>(m) * m)
        fatal("frank: output size is not m * m");
    for (int32_t k = 0; k < m * m; k++) {
        // the product is reduced modulo m in integers, so the angle is exact to double precision
        const int32_t phase_steps = ((k / m) * (k % m)) % m;
        const double angle = TWO_PI * static_cast<double>(phase_steps) / static_cast<double>(m);
        out[k] = std::complex<float>(static_cast<float>(std::cos(angle)), static_cast<float>(std::sin(angle)));
    }
    return {};
}

double segment_amplitude(int32_t sps) {
    MODULE_ASSERT(sps >= 1, "segment_amplitude: sps below 1");
    return std::sqrt(static_cast<double>(sps) / static_cast<double>(AMP_REF_SPS));
}

}  // namespace modem
