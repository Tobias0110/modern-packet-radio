// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Kernels of the idle stage (task 0074 item 4b): the hot loops of the fused decimating filter and of the gate, as plain functions behind a
// kernel boundary (the pattern of viterbi_kernel.h and fft_kernel.h), so that a NEON variant can be added without touching the modules.
//
// Variants (each in its own file, the build picks the production one by MODEM_SIMD):
//   idle_*_scalar   idle_kernel_scalar.cpp      the specification and the test reference (float32, summed in the order of the loops below)
//   idle_*          idle_select_<simd>.cpp      the production kernel of this build ("scalar" unless the NEON variant of the kernel is kept, see idle_select_neon.cpp)
// Rules for a vector variant (task 0074 item 4d): float kernels within 1e-5 of the output RMS of the scalar kernel, no -ffast-math.
#ifndef MODEM_RX_IDLE_KERNEL_H
#define MODEM_RX_IDLE_KERNEL_H

#include <complex>
#include <cstdint>

#include "forward.h"

namespace modem {

// Real taps on complex float32 data, decimating or not: out[j] = sum_{u < taps.size()} taps[u] x in[step x j + u], j < out.size(). `in` holds
// at least step x (out.size() - 1) + taps.size() values; `in` and `out` do not overlap. (The fused channel filter with step 4, the matched filter of the gate
// with step 4; taps in the order of the data, so a symmetric filter needs no reversal.)
void idle_fir_scalar(Span<const float> taps, Span<const std::complex<float>> in, int32_t step, Span<std::complex<float>> out);

// One row of the gate's preamble correlation: row[k] = m[stride x k] x pre_conj[k], k < row.size(); returns sum_k |m[stride x k]|^2 (float32, in order).
float idle_gate_row_scalar(Span<const std::complex<float>> m, int32_t stride, Span<const std::complex<float>> pre_conj, Span<std::complex<float>> row);

// max_k |v[k]|^2, k < v.size() (at least one value); NaN values are skipped (a NaN never compares greater).
float idle_max_norm_scalar(Span<const std::complex<float>> v);

// Window sums of the power edges (PowerEdges): sums[i] = sum_{j < w} |z[i + j]|^2 for i = 0 .. n - w (n = z.size()), in double: the first one directly, the others as
// running sums (add the new sample, subtract the oldest, clamped at 0), the same arithmetic as the loop of window_edges (task 0073). n >= w >= 1, sums.size() >= n - w + 1.
void idle_window_sums_scalar(Span<const std::complex<float>> z, int32_t w, Span<double> sums);

#ifdef MODEM_HAVE_NEON
// NEON variant of the FIR (idle_kernel_neon.cpp, armhf builds with MODEM_SIMD=neon only), same contracts; tests compare them with the scalar kernels (1e-5 of the output RMS).
void idle_fir_neon(Span<const float> taps, Span<const std::complex<float>> in, int32_t step, Span<std::complex<float>> out);
#endif

// The production kernels of this build, same contracts, and the name of the variant.
void idle_fir(Span<const float> taps, Span<const std::complex<float>> in, int32_t step, Span<std::complex<float>> out);
float idle_gate_row(Span<const std::complex<float>> m, int32_t stride, Span<const std::complex<float>> pre_conj, Span<std::complex<float>> row);
float idle_max_norm(Span<const std::complex<float>> v);
void idle_window_sums(Span<const std::complex<float>> z, int32_t w, Span<double> sums);
const char* idle_kernel_variant();

}  // namespace modem

#endif
