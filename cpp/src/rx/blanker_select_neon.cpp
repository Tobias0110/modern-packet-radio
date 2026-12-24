// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Production blanker kernel of the build MODEM_SIMD=neon (cpp/build.py compiles exactly one blanker_select_*.cpp): the NEON variant of blanker_kernel_neon.cpp
// (task 0074 item 4d; kept or dropped by the board measurement, analysis/results/idle_board_0074/report.md).
#include "base/span.h"
#include "rx/blanker_kernel.h"

namespace modem {

void blanker_block_power(Span<const float> taps, Span<const std::complex<float>> u, Span<float> pw) {
    blanker_block_power_neon(taps, u, pw);
}

const char* blanker_block_power_variant() { return "neon"; }

void blanker_mix(Span<const std::complex<float>> x, Span<const std::complex<float>> w, Span<std::complex<float>> out) {
    blanker_mix_scalar(x, w, out);
}

// board 2026-11-20 (idle_board_0075, board_blank0075.log): NEON 9.2 against 13.1 us per 1024 samples, but the mixing is 8.3 of 83 ms of the
// blanker stage: -0.6 % of the stage, below the 10 % rule -> scalar in production; the NEON variant stays built and tested
const char* blanker_mix_variant() { return "scalar (NEON variant below the 10 % rule)"; }

}  // namespace modem
