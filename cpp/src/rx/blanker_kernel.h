// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Hot loop of the impulse blanker: side-band filter and block power (handoff "Impulse blanker" sections 2 and 3).
//
//   pw[b] = (1 / 9) sum over i = 0 .. 8 of | sum over t = 0 .. 64 of taps[t] u[9 b + i + t] |^2
//
// u holds the MIXED samples (input x exp(-j 2 pi fc n / fs), fc = -43.75 kHz), u[0] is the first tap input of the first output, so that
// output n of the stream (zero group delay, "same" convolution) is the correlation of u[n - 32 .. n + 32] with the symmetric real
// taps. u.size() == 9 pw.size() + 64. The taps are the 65 real symmetric low-pass taps (taps[t] == taps[64 - t]).
//
// Variants (each result is independent of how the outputs are batched: every output has a fixed order of operations):
//   blanker_block_power_scalar   blanker_kernel_scalar.cpp   the specification and test reference: symmetric fold, float32
//   blanker_block_power          blanker_select_<simd>.cpp   the production kernel chosen by the build (MODEM_SIMD); today all builds
//                                                            select the scalar kernel, a NEON variant follows when the board asks
#ifndef MODEM_RX_BLANKER_KERNEL_H
#define MODEM_RX_BLANKER_KERNEL_H

#include <complex>
#include <cstdint>

#include "forward.h"

namespace modem {

static constexpr int32_t BLANKER_BLOCK = 9;          // samples per block: round(40 us x 226400)
static constexpr int32_t BLANKER_TAPS = 65;
static constexpr int32_t BLANKER_HALF_TAPS = 32;     // group delay of the centred filter

void blanker_block_power_scalar(Span<const float> taps, Span<const std::complex<float>> u, Span<float> pw);

#ifdef MODEM_HAVE_NEON
// NEON variant (blanker_kernel_neon.cpp, armhf builds with MODEM_SIMD=neon only): no fold, other summation order, 1e-5 of the output RMS against the scalar kernel.
void blanker_block_power_neon(Span<const float> taps, Span<const std::complex<float>> u, Span<float> pw);
#endif

// Mixing (task 0075 item 2d): out[i] = x[i] w[i] (complex product, w = the slice of the mixing table exp(-j 2 pi fc n / fs); the caller splits a
// call at the wrap of the table, so x, w and out have the same length and the three do not overlap).
//   re = x.re w.re - x.im w.im,  im = x.re w.im + x.im w.re   (float32, each product rounded, no fused multiply-add in the specification)
// Per element the operations do not depend on the batching: any split gives identical results in one variant.
//   blanker_mix_scalar   blanker_kernel_scalar.cpp   the specification (the loop the blanker had before task 0075 item 2d)
//   blanker_mix          blanker_select_<simd>.cpp   the production kernel of the build
//   blanker_mix_neon     blanker_kernel_neon.cpp     4 samples per step (vld2q / vmulq / vmlsq): the same operations, not fused, so identical
//                                                    to the unfused scalar result; the stated bound is 2^-22 (2.4e-7) of |x| |w| per component
void blanker_mix_scalar(Span<const std::complex<float>> x, Span<const std::complex<float>> w, Span<std::complex<float>> out);
#ifdef MODEM_HAVE_NEON
void blanker_mix_neon(Span<const std::complex<float>> x, Span<const std::complex<float>> w, Span<std::complex<float>> out);
#endif
void blanker_mix(Span<const std::complex<float>> x, Span<const std::complex<float>> w, Span<std::complex<float>> out);
const char* blanker_mix_variant();

// The production kernel of this build and its name.
void blanker_block_power(Span<const float> taps, Span<const std::complex<float>> u, Span<float> pw);
const char* blanker_block_power_variant();

}  // namespace modem

#endif
