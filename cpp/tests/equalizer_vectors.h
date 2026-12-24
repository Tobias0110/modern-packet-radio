// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Vector checker for the equaliser (task 0075 item 3b, stage 13 + 14): kind "equalizer" (tools/gen_cpp_rx_vectors.py build_equalizer). Test code only;
// called by vectors.test.cpp (suite Vectors).
#ifndef MODEM_TESTS_EQUALIZER_VECTORS_H
#define MODEM_TESTS_EQUALIZER_VECTORS_H

#include "vector_reader.h"

namespace modem_test {

// kind "equalizer": rx_v1_eq.lagrange / regressors (the stored `lagrange` case of sim/vectors/stages/rx_stages.json and xorshift streams of the
// vector file), eq_train / eq_press / eq_train_select against the stored `equalizer` case and against the float32 problems of the file (header and
// payload sizes, tap counts, with / without the constant regressor, bisected near ties). Bounds: weights 1e-5 of the largest weight, nv and PRESS 1e-5
// relative; the chosen tap count must be identical except float32 ties (PRESS of the two candidates within 1e-6 relative), which are counted and printed
// with the largest errors.
void check_equalizer(const JsonValue& root, const char* path);

}  // namespace modem_test

#endif
