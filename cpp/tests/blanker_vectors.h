// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Vector checker of the impulse blanker (task 0074 item 4c): kind "blanker" (cpp/tests/vectors/blanker.json, written by hand: it only names
// the directories of sim/vectors/blanker/, no generated data). Test code only; called by vectors.test.cpp (suite Vectors).
#ifndef MODEM_TESTS_BLANKER_VECTORS_H
#define MODEM_TESTS_BLANKER_VECTORS_H

#include "vector_reader.h"

namespace modem_test {

// For every directory of "sets": taps, block powers and 125-block medians within 1e-5 relative, events exact, blank mask (the output stream)
// equal to the input with the events zeroed, occupied fraction and floor against the reference, with several splits of the input (down to
// 1-sample blocks) giving identical results. Float32 ties are counted and printed.
void check_blanker(const JsonValue& root, const char* path);

}  // namespace modem_test

#endif
