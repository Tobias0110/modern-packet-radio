// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "base/matrix.h"
#include "dsp/small_linalg.h"

#include <cmath>

namespace modem {

typedef std::complex<double> Cd;

// numpy.linalg.inv / eigvalsh of rx_v1_eq.train: Cholesky factor of a Hermitian positive definite matrix
bool cholesky_factor(MatrixSpan<Cd> a) {
    const int32_t p = static_cast<int32_t>(a.rows());
    MODULE_ASSERT(p >= 1 && p <= LINALG_MAX_DIM && a.cols() == p, "cholesky_factor: the matrix must be square, 1 to LINALG_MAX_DIM");
    for (int32_t j = 0; j < p; j++) {
        double d = a.at(j, j).real();
        for (int32_t k = 0; k < j; k++)
            d -= std::norm(a.at(j, k));
        if (!(d > 0.0) || !std::isfinite(d))
            return false;
        const double ljj = std::sqrt(d);
        a.at(j, j) = Cd(ljj, 0.0);
        for (int32_t i = j + 1; i < p; i++) {
            Cd s = a.at(i, j);
            for (int32_t k = 0; k < j; k++)
                s -= a.at(i, k) * std::conj(a.at(j, k));
            a.at(i, j) = s / ljj;
        }
    }
    return true;
}

// x = A^-1 x: forward substitution with L, back substitution with L^H
void cholesky_solve(MatrixSpan<const Cd> l, Span<Cd> x) {
    const int32_t p = static_cast<int32_t>(l.rows());
    MODULE_ASSERT(p >= 1 && l.cols() == p && x.size() >= p, "cholesky_solve: bad size");
    for (int32_t i = 0; i < p; i++) {
        Cd s = x[i];
        for (int32_t k = 0; k < i; k++)
            s -= l.at(i, k) * x[k];
        x[i] = s / l.at(i, i).real();
    }
    for (int32_t i = p - 1; i >= 0; i--) {
        Cd s = x[i];
        for (int32_t k = i + 1; k < p; k++)
            s -= std::conj(l.at(k, i)) * x[k];
        x[i] = s / l.at(i, i).real();
    }
}

// numpy.linalg.inv: column k of the inverse solves A x = e_k
void cholesky_inverse(MatrixSpan<const Cd> l, MatrixSpan<Cd> inv, Span<Cd> column) {
    const int32_t p = static_cast<int32_t>(l.rows());
    MODULE_ASSERT(l.cols() == p && inv.rows() == p && inv.cols() == p && column.size() >= p, "cholesky_inverse: bad size");
    for (int32_t k = 0; k < p; k++) {
        for (int32_t i = 0; i < p; i++)
            column[i] = Cd(i == k ? 1.0 : 0.0, 0.0);
        cholesky_solve(l, column);
        for (int32_t i = 0; i < p; i++)
            inv.at(i, k) = column[i];
    }
}

}  // namespace modem
