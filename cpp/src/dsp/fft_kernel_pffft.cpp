// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// PFFFT wrapper (task 0074 item 3): the production FFT kernel. PFFFT itself is third-party C in cpp/third_party/pffft, unchanged.
//
// Complex transform, ordered output (pffft_transform_ordered), forward = exp(-...) unscaled, backward = exp(+...) unscaled, as
// fft_kernel_scalar.cpp. PFFFT wants 16-byte aligned input and output in the SSE build (an assert inside PFFFT); the wrapper
// passes the caller's arrays straight through when both are 16-byte aligned and otherwise copies through the aligned `stage`
// array of the tables, so any Span<std::complex<float>> is accepted. PFFFT writes to `work` on every call (see fft_kernel.h).
#include <cstdint>
#include <cstring>

#include "base/check.h"
#include "dsp/fft_kernel.h"
#include "pffft.h"

namespace modem {

Nullable<PFFFT_Setup> fft_pffft_new_setup(int32_t n) {
    if (n < FFT_PFFFT_MIN_SIZE || n > FFT_LARGE_MAX_SIZE)
        return nullptr;
    return pffft_new_setup(static_cast<int>(n), PFFFT_COMPLEX);   // the C call; null on failure
}

void fft_pffft_destroy_setup(NonNull<PFFFT_Setup> setup) { pffft_destroy_setup(setup.raw()); }

const char* fft_pffft_variant() {
    switch (pffft_simd_size()) {
    case 1:
        return "pffft-scalar";
    default:
        return pffft_simd_arch()[0] == 'N' ? "pffft-neon" : "pffft-sse";
    }
}

void fft_transform_pffft(const FftTables& tables, Span<const std::complex<float>> in, Span<std::complex<float>> out, bool inverse) {
    const NonNull<PFFFT_Setup> setup = tables.pffft_setup.get();
    const pffft_direction_t direction = inverse ? PFFFT_BACKWARD : PFFFT_FORWARD;
    const size_t bytes = static_cast<size_t>(tables.n) * sizeof(std::complex<float>);
    MODULE_ASSERT(in.size() == tables.n && out.size() == tables.n, "fft_transform: input or output size is not the transform size");
    MODULE_ASSERT(in.data() == out.data() || in.data() + tables.n <= out.data() || out.data() + tables.n <= in.data(), "fft_transform: partially overlapping input and output");
    const bool aligned = (reinterpret_cast<uintptr_t>(in.data()) & 15u) == 0 && (reinterpret_cast<uintptr_t>(out.data()) & 15u) == 0;
    if (aligned) {
        pffft_transform_ordered(setup.raw(), reinterpret_cast<const float*>(in.data()), reinterpret_cast<float*>(out.data()), tables.pffft_work.data(), direction);
        return;
    }
    MODULE_ASSERT(!tables.pffft_stage.is_empty(), "fft_transform_pffft: unaligned arrays and no staging array (FftBank needs 16-byte aligned arrays)");
    memcpy(tables.pffft_stage.data(), static_cast<const void*>(in.data()), bytes);
    pffft_transform_ordered(setup.raw(), tables.pffft_stage.data(), tables.pffft_stage.data(), tables.pffft_work.data(), direction);
    memcpy(static_cast<void*>(out.data()), tables.pffft_stage.data(), bytes);
}

}  // namespace modem
