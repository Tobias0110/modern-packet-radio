// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// FFT kernels (task 0073 item 5b): complex float32, power-of-two sizes, in-place or out-of-place, no allocation.
//
// Conventions (NumPy): forward X[k] = sum_n x[n] exp(-2 pi j n k / N), unscaled (np.fft.fft / scipy.fft.fft); the inverse kernel
// uses exp(+...) and is ALSO unscaled: the 1 / N of np.fft.ifft is applied by Fft::inverse, not by the kernel, so that a vector
// kernel can fuse it later. Output in natural order (no bit-reversed or "ordered" variants).
//
// Variants (each in its own file, the build picks the production one by MODEM_SIMD, as the Viterbi kernels):
//   fft_transform_scalar   fft_kernel_scalar.cpp   radix-2 decimation in time; the specification and the test reference
//   fft_transform_pffft    fft_kernel_pffft.cpp    PFFFT (third_party/pffft, unchanged) behind a wrapper: ordered output, sizes
//                                                  FFT_PFFFT_MIN_SIZE .. FFT_LARGE_MAX_SIZE (task 0074 item 3, 0076); SSE, NEON or scalar code
//                                                  inside PFFFT as the build decides (compile flags in cpp/build.py)
//   fft_transform          fft_select_<simd>.cpp   the production kernel of this build: PFFFT where tables.pffft_setup is set (every size
//                                                  from FFT_PFFFT_MIN_SIZE), the scalar kernel for the sizes 2, 4, 8
#ifndef MODEM_DSP_FFT_KERNEL_H
#define MODEM_DSP_FFT_KERNEL_H

#include <complex>
#include <cstdint>

#include "base/pointers.h"
#include "base/span.h"

struct PFFFT_Setup;   // PFFFT's opaque setup type (third_party/pffft, global namespace); held in a Nullable, only dereferenced at the C calls

namespace modem {

static constexpr int32_t FFT_MAX_SIZE = 4096;          // the largest size of dsp/fft.h (class Fft)
static constexpr int32_t FFT_LARGE_MAX_SIZE = 131072;  // the largest size of the kernels: 8192 .. 131072 are held by dsp/fft_bank.h (task 0076 item 2)
// PFFFT complex transforms need N to be a multiple of 16 in the SIMD builds (SSE, NEON); the wrapper uses PFFFT from 16 in every
// build, also the scalar-PFFFT one, so the sizes do not depend on MODEM_SIMD.
static constexpr int32_t FFT_PFFFT_MIN_SIZE = 16;

// Tables of one size N (computed by Fft::create from N in double, rounded once to float).
struct FftTables {
    int32_t n;                           // power of two, 2 .. FFT_LARGE_MAX_SIZE
    Span<const std::complex<float>> twiddle;  // exp(-2 pi j k / N), k < N / 2 (empty for the PFFFT sizes)
    Span<const int32_t> bit_reverse;          // bit-reversed index of i, i < N (an involution; empty for the PFFFT sizes)
    // PFFFT state (task 0074), all three null for the sizes below FFT_PFFFT_MIN_SIZE. The setup is read-only; `work` and `stage` are
    // aligned scratch arrays of 2 N floats each, WRITTEN by every transform: one Fft (one set of tables) must not run two transforms
    // at the same time (one Fft per thread). `stage` may be null (FftBank, task 0076): then the arrays passed to the transform must be 16-byte
    // aligned (aborts otherwise), and `work` is shared by all sizes of the bank.
    Nullable<PFFFT_Setup> pffft_setup;
    Span<float> pffft_work;
    Span<float> pffft_stage;
};

// PFFFT setup of one size (allocates; called by Fft::create only). Null on failure or for a size PFFFT does not take.
Nullable<PFFFT_Setup> fft_pffft_new_setup(int32_t n);
void fft_pffft_destroy_setup(NonNull<PFFFT_Setup> setup);
// Name of the code PFFFT runs in this build: "pffft-sse", "pffft-neon" or "pffft-scalar".
const char* fft_pffft_variant();

// PFFFT transform of tables.n points (tables.pffft_setup must be set). Same contract as fft_transform_scalar: forward unscaled
// exp(-...), inverse exp(+...) unscaled, natural order, in place or separate arrays. Any alignment of in and out.
void fft_transform_pffft(const FftTables& tables, Span<const std::complex<float>> in, Span<std::complex<float>> out, bool inverse);

// One transform of tables.n points. `in` and `out` are each tables.n elements; they are either the same array (in place) or two
// arrays that do not overlap. inverse: conjugated twiddles (exp(+...)), no scaling. Programming error to pass partial overlap.
void fft_transform_scalar(const FftTables& tables, Span<const std::complex<float>> in, Span<std::complex<float>> out, bool inverse);

// The production kernel of this build and its name ("scalar" until a NEON kernel exists).
void fft_transform(const FftTables& tables, Span<const std::complex<float>> in, Span<std::complex<float>> out, bool inverse);
const char* fft_transform_variant();

}  // namespace modem

#endif
