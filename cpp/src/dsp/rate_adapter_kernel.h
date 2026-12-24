// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Kernel of the RX rate adapter (task 0075 item 2b): the polyphase FIR as a plain function behind a kernel boundary (pattern of idle_kernel.h).
//
// Variants (each in its own file, the build picks the production one by MODEM_SIMD):
//   rate_adapter_fir_scalar   rate_adapter_kernel_scalar.cpp   the specification and the test reference (float32, summed in tap order)
//   rate_adapter_fir_neon     rate_adapter_kernel_neon.cpp     armhf builds with MODEM_SIMD=neon; kept as production only if the board measurement says so
//   rate_adapter_fir          rate_adapter_select_<simd>.cpp   the production kernel of this build
// Rules for a vector variant: float kernels within 1e-5 of the output RMS of the scalar kernel, no -ffast-math.
#ifndef MODEM_DSP_RATE_ADAPTER_KERNEL_H
#define MODEM_DSP_RATE_ADAPTER_KERNEL_H

#include <complex>
#include <cstdint>

#include "forward.h"

namespace modem {

static constexpr int32_t RATE_ADAPTER_KERNEL_TAPS = 16;   // taps per phase (RATE_ADAPTER_TAPS_PER_PHASE of the generated constants; checked in rate_adapter.cpp)

// out.size() outputs of a polyphase filter: output k uses the phase p_k and the 16 inputs in[b_k .. b_k + 15] with the taps table[16 p_k .. 16 p_k + 15]
// (taps in the order of the data): out[k] = sum_{u < 16} table[16 p_k + u] x in[b_k + u]. p_0 = phase, b_0 = 0; then p += step_m; b += p / up; p %= up
// (0 <= phase < up, 1 <= step_m < up x 16). table holds up x 16 floats; `in` holds b_{out.size()-1} + 16 values; `in` and `out` do not overlap.
void rate_adapter_fir_scalar(Span<const float> table, int32_t up, int32_t step_m, int32_t phase, Span<const std::complex<float>> in, Span<std::complex<float>> out);

#ifdef MODEM_HAVE_NEON
// NEON variant (rate_adapter_kernel_neon.cpp), same contract; tests compare it with the scalar kernel (1e-5 of the output RMS).
void rate_adapter_fir_neon(Span<const float> table, int32_t up, int32_t step_m, int32_t phase, Span<const std::complex<float>> in, Span<std::complex<float>> out);
#endif

// The production kernel of this build, same contract, and the name of the variant.
void rate_adapter_fir(Span<const float> table, int32_t up, int32_t step_m, int32_t phase, Span<const std::complex<float>> in, Span<std::complex<float>> out);
const char* rate_adapter_kernel_variant();

}  // namespace modem

#endif
