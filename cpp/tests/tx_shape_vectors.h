// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Vector checker for kind "tx_shape" (tools/gen_cpp_tx_shape_vectors.py, task 0072 items 5d-5e): QAM mapper, pilots, Frank sequences,
// RRC taps, ramps, shaping and complete bursts against the Python reference. Test code only; called by vectors.test.cpp (suite Vectors).
#ifndef MODEM_TESTS_TX_SHAPE_VECTORS_H
#define MODEM_TESTS_TX_SHAPE_VECTORS_H

#include "vector_reader.h"

namespace modem_test {

// Reads the stage files named in the vector file (relative to the repository root) and checks everything; failures go through expect_*.
void check_tx_shape(const JsonValue& root, const char* path);

}  // namespace modem_test

#endif
