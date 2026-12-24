// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Vector checker for the receiver DC removal (task 0092 A): kind "dc_removal" (tools/gen_cpp_dc_vectors.py). Test code only; called by vectors.test.cpp.
#ifndef MODEM_TESTS_DC_VECTORS_H
#define MODEM_TESTS_DC_VECTORS_H

#include "vector_reader.h"

namespace modem_test {

// kind "dc_removal": (1) DcRemover replays the recorded call script of analysis/rx_dc.py on the synthetic stream (computed here exactly as the generator does):
// the constants of the file equal the port's; the estimate after every recorded commit agrees to 1e-9 of the largest |line| of the case; the stats are equal;
// the subtracted output at the stored samples agrees to 1e-6 of |line| (one float32 rounding of the estimate) and the output sum to 1e-9 relative of the sum of
// |samples|. (2) eq_train_select_column against rx_v1_eq.train_select(const=column): the same taps and constant choice, nv to 1e-6 relative, the weights to 1e-5
// of the largest weight (float32 rows in both).
void check_dc_removal(const JsonValue& root, const char* path);

}  // namespace modem_test

#endif
