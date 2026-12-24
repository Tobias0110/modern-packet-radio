// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "fec/quantise.h"

#include <cmath>

#include "base/check.h"
#include "base/span.h"
#include "fec/soft_status.h"

namespace modem {

// sim/viterbi_int.py adaptive_scale
SoftScale adaptive_scale(Span<const float> llr) {
    double sum = 0.0;
    ptrdiff_t non_zero = 0;
    for (ptrdiff_t i = 0; i < llr.size(); i++) {
        if (!std::isfinite(llr[i]))
            return SoftScale{SoftStatus::ERASED, 0.0};
        const double a = std::fabs(static_cast<double>(llr[i]));
        if (a > 0.0) {
            sum += a;
            non_zero++;
        }
    }
    if (non_zero == 0)
        return SoftScale{SoftStatus::VALID, 1.0};
    const double mean = sum / static_cast<double>(non_zero);
    if (!(mean > 0.0))   // sum underflow cannot happen for float entries in double, kept for the same guard as the Python rule
        return SoftScale{SoftStatus::VALID, 1.0};
    return SoftScale{SoftStatus::VALID, (QUANT_TARGET * QUANT_QMAX) / mean};
}

// sim/viterbi_int.py quantise (np.rint = round half to even, np.clip)
SoftStatus quantise_with_scale(Span<const float> llr, double scale, Span<int8_t> out) {
    // impossible by construction: both callers slice out and llr with the same n_tx (one coded_bits formula of the same layout entry) or
    // HEADER_CODED_BITS
    if (out.size() != llr.size())
        fatal("quantise: output size differs from the input size");
    if (!std::isfinite(scale)) {
        for (ptrdiff_t i = 0; i < out.size(); i++)
            out[i] = 0;
        return SoftStatus::ERASED;
    }
    for (ptrdiff_t i = 0; i < llr.size(); i++) {
        if (!std::isfinite(llr[i])) {
            for (ptrdiff_t j = 0; j < out.size(); j++)
                out[j] = 0;
            return SoftStatus::ERASED;
        }
        double q = std::nearbyint(static_cast<double>(llr[i]) * scale);   // default rounding mode: to nearest, ties to even
        if (q > QUANT_QMAX)
            q = QUANT_QMAX;
        if (q < -QUANT_QMAX)
            q = -QUANT_QMAX;
        out[i] = static_cast<int8_t>(q);
    }
    return SoftStatus::VALID;
}

SoftScale quantise_codeword(Span<const float> llr, Span<int8_t> out) {
    const SoftScale scale = adaptive_scale(llr);
    if (!scale.succeeded()) {
        for (ptrdiff_t i = 0; i < out.size(); i++)
            out[i] = 0;
        return scale;
    }
    const SoftStatus done = quantise_with_scale(llr, scale.scale, out);
    if (done != SoftStatus::VALID)
        return SoftScale{done, 0.0};
    return scale;
}

}  // namespace modem
