// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Vector checker for the V3b equaliser (task 0091 V.1, stage 16): kind "v3b" (tools/gen_cpp_v3b_vectors.py). Test code only; called by vectors.test.cpp.
#ifndef MODEM_TESTS_V3B_VECTORS_H
#define MODEM_TESTS_V3B_VECTORS_H

#include "vector_reader.h"

namespace modem_test {

// kind "v3b": V3bEqualizer::solve and apply against analysis/rx_v1_eq.py v3b on four study bursts (float32-rounded inputs, double inside the Python reference):
// the constants kappa and the candidate windows of the file equal V3B_KAPPA / V3B_WINDOWS_MS; the chosen window is identical; the error estimate of every window and
// nv agree to 1e-6 relative; the taps at every update to 1e-6 of the largest tap; the single-window sums A, b to 1e-6 of the largest entry and the leverage to 1e-6
// relative; the equalised payload symbols to 1e-5 of the RMS of the stored values (they are float32). The bounds are those of docs/cpp-port/v3b-specification.md
// section 4 (taps 1e-6, z 1e-5, nv 1e-6, the chosen window identical).
void check_v3b(const JsonValue& root, const char* path);

}  // namespace modem_test

#endif
