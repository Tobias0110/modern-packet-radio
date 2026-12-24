// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Production idle kernels of the build MODEM_SIMD=neon (cpp/build.py compiles exactly one idle_select_*.cpp): the NEON FIR of idle_kernel_neon.cpp (kept by the board measurement of
// task 0074 item 4d), the scalar kernels for gate row, max norm and window sums (their NEON variants were measured and dropped) (rule and numbers: analysis/results/idle_board_0074/report.md).
#include "base/span.h"
#include "rx/idle_kernel.h"

namespace modem {

void idle_fir(Span<const float> taps, Span<const std::complex<float>> in, int32_t step, Span<std::complex<float>> out) {
    idle_fir_neon(taps, in, step, out);
}

float idle_gate_row(Span<const std::complex<float>> m, int32_t stride, Span<const std::complex<float>> pre_conj, Span<std::complex<float>> row) {
    return idle_gate_row_scalar(m, stride, pre_conj, row);
}

float idle_max_norm(Span<const std::complex<float>> v) { return idle_max_norm_scalar(v); }

void idle_window_sums(Span<const std::complex<float>> z, int32_t w, Span<double> sums) { idle_window_sums_scalar(z, w, sums); }

const char* idle_kernel_variant() { return "neon: fir; scalar: gate_row, max_norm, window_sums"; }

}  // namespace modem
