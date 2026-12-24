// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Production rate adapter kernel of the build MODEM_SIMD=scalar (cpp/build.py compiles exactly one rate_adapter_select_*.cpp): the scalar kernel.
#include "base/span.h"
#include "dsp/rate_adapter_kernel.h"

namespace modem {

void rate_adapter_fir(Span<const float> table, int32_t up, int32_t step_m, int32_t phase, Span<const std::complex<float>> in, Span<std::complex<float>> out) {
    rate_adapter_fir_scalar(table, up, step_m, phase, in, out);
}

const char* rate_adapter_kernel_variant() { return "scalar"; }

}  // namespace modem
