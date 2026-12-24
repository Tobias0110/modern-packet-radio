// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Production rate adapter kernel of the build MODEM_SIMD=neon (cpp/build.py compiles exactly one rate_adapter_select_*.cpp): the SCALAR kernel until the board measurement
// decides (a NEON kernel stays only if the stage improves by more than 10 %, task 0074 item 4d rule); rate_adapter_fir_neon is built and tested, and timed by rate_adapter_bench.
#include "base/span.h"
#include "dsp/rate_adapter_kernel.h"

namespace modem {

void rate_adapter_fir(Span<const float> table, int32_t up, int32_t step_m, int32_t phase, Span<const std::complex<float>> in, Span<std::complex<float>> out) {
    rate_adapter_fir_neon(table, up, step_m, phase, in, out);
}

// board 2026-11-20 (idle_board_0075): NEON 22.8 against scalar 32.4 ms per s of output (-30 %; rule: keep when > 10 % of the stage)
const char* rate_adapter_kernel_variant() { return "neon"; }

}  // namespace modem
