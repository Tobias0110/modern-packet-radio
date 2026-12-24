// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Vector checker for the RX rate adapter (task 0075 item 2b): kind "rate_adapter" (tools/gen_cpp_rx_vectors.py). Test code only; called by vectors.test.cpp (suite Vectors).
#ifndef MODEM_TESTS_RATE_ADAPTER_VECTORS_H
#define MODEM_TESTS_RATE_ADAPTER_VECTORS_H

#include "vector_reader.h"

namespace modem_test {

// kind "rate_adapter": per io rate the design (L, M, cut-off, delay), 80 prototype taps against the Python double values, and the RateAdapter output
// (the production kernel, the scalar kernel and, in NEON builds, the NEON kernel; whole input and 1-sample blocks) against analysis/rate_adapter_0063.py
// adapter(); the largest errors relative to the output RMS are printed.
void check_rate_adapter(const JsonValue& root, const char* path);

}  // namespace modem_test

#endif
