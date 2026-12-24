// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Production FFT kernel of the build MODEM_SIMD=vext: PFFFT with SSE on x86 (native); NEON is not enabled here.
// cpp/build.py compiles exactly one fft_select_*.cpp. PFFFT from FFT_PFFFT_MIN_SIZE, the scalar radix-2 kernel (the reference) below.
#include "dsp/fft_kernel.h"

namespace modem {

void fft_transform(const FftTables& tables, Span<const std::complex<float>> in, Span<std::complex<float>> out, bool inverse) {
    if (!tables.pffft_setup.is_null())
        fft_transform_pffft(tables, in, out, inverse);
    else
        fft_transform_scalar(tables, in, out, inverse);
}

const char* fft_transform_variant() { return fft_pffft_variant(); }

}  // namespace modem
