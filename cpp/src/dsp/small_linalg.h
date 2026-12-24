// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Small dense linear algebra in double for the equaliser (task 0075 item 3b, stage 14): Hermitian positive definite p x p matrices, p <= 16.
// Replaces numpy.linalg.inv / eigvalsh of analysis/rx_v1_eq.py train (mathematically identical reformulation, porting guide 3): the explicit
// inverse comes from a Cholesky factorisation, the eigenvalue sums trace(A (A + lam I)^-1) and trace((A (A + lam I)^-1)^2) of train() are traces
// of the inverse (see equalizer.h). Row-major storage, caller-provided buffers, no allocation; only the lower triangle of a matrix is read.
#ifndef MODEM_DSP_SMALL_LINALG_H
#define MODEM_DSP_SMALL_LINALG_H

#include <complex>
#include <cstdint>

#include "forward.h"

namespace modem {

static constexpr int32_t LINALG_MAX_DIM = 16;

// A = L L^H, in place: the lower triangle of the square matrix `a` (p x p, p = a.rows()) becomes L (the strict upper triangle is not touched).
// False when a pivot is not positive or not finite (the matrix is not positive definite): the contents are then undefined.
bool cholesky_factor(MatrixSpan<std::complex<double>> a);

// x = A^-1 x in place from the factor l of cholesky_factor (p x p, x of length >= p).
void cholesky_solve(MatrixSpan<const std::complex<double>> l, Span<std::complex<double>> x);

// inv = A^-1 (the full Hermitian p x p matrix) from the factor l; `column` is scratch of length p.
void cholesky_inverse(MatrixSpan<const std::complex<double>> l, MatrixSpan<std::complex<double>> inv, Span<std::complex<double>> column);

}  // namespace modem

#endif
