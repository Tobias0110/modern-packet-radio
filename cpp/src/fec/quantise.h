// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Soft-value quantiser in front of the integer Viterbi: float LLR -> int8, one codeword per call
// (sim/viterbi_int.py adaptive_scale + quantise; docs/cpp-port/precision-study-20261029.md section 3: 8 bit, adaptive, target 0.5).
//
// Rule: scale = QUANT_TARGET x QUANT_QMAX / mean|llr| over the non-zero entries (1.0 when every entry is 0);
// q = clip(rint(llr x scale), -QUANT_QMAX, +QUANT_QMAX) with round half to even.
//
// Arithmetic: the sum, the mean, the scale and the product llr x scale are `double` (the Python rule runs in float64). Python sums
// pairwise (NumPy), this code sequentially, so the scale can differ in the last ulp; a value whose product lies exactly on a .5
// boundary can then round to the neighbouring integer. Tolerance (tested, cpp/tests/run_vectors.cpp kind "quantiser"): relative
// scale difference below 1e-12 and q equal to the Python q except by at most 1 where |llr x scale| is within 1e-9 of a .5 boundary.
#ifndef MODEM_FEC_QUANTISE_H
#define MODEM_FEC_QUANTISE_H

#include <cstdint>

#include "forward.h"
#include "modem_constants.h"

namespace modem {

// QUANT_TARGET (0.5: fraction of full scale that the mean |llr| is mapped to) and QUANT_QMAX (127 = 2^(8-1) - 1; -128 is never
// produced) are generated from sim/viterbi_int.py (modem_constants.h, task 0072 item 5d).

// sim/viterbi_int.py adaptive_scale(): the scale of one codeword. A NaN or infinite entry (an LLR is always finite) gives
// status ERASED (scale 0), not an error.
SoftScale adaptive_scale(Span<const float> llr);

// sim/viterbi_int.py quantise() for one codeword with a given scale. out.size() must equal llr.size().
// A different size aborts (a programming error). A NaN or infinite entry or scale gives ERASED and `out` is set to all zeros.
SoftStatus quantise_with_scale(Span<const float> llr, double scale, Span<int8_t> out);

// adaptive_scale() then quantise_with_scale(); the scale used is returned (for diagnostics and tests).
// A size mismatch aborts. ERASED (a non-finite entry): `out` is all zeros and the scale 0.
SoftScale quantise_codeword(Span<const float> llr, Span<int8_t> out);

}  // namespace modem

#endif
