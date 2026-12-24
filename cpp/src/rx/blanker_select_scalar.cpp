// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Production blanker kernel of the build MODEM_SIMD=scalar (cpp/build.py compiles exactly one blanker_select_*.cpp).
// No scalar-specific variant of the hot loop is written yet (task 0074 item 4c): the scalar kernel is the production kernel until the board asks.
#include "base/span.h"
#include "rx/blanker_kernel.h"

namespace modem {

void blanker_block_power(Span<const float> taps, Span<const std::complex<float>> u, Span<float> pw) {
    blanker_block_power_scalar(taps, u, pw);
}

const char* blanker_block_power_variant() { return "scalar"; }

void blanker_mix(Span<const std::complex<float>> x, Span<const std::complex<float>> w, Span<std::complex<float>> out) {
    blanker_mix_scalar(x, w, out);
}

const char* blanker_mix_variant() { return "scalar"; }

}  // namespace modem
