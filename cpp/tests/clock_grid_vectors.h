// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Vector checker for the sample-clock grid search (task 0075 item 3b, stage 17): kind "clock_grid" (tools/gen_cpp_clock_vectors.py). Test code only;
// called by vectors.test.cpp (suite Vectors).
#ifndef MODEM_TESTS_CLOCK_GRID_VECTORS_H
#define MODEM_TESTS_CLOCK_GRID_VECTORS_H

#include "vector_reader.h"

namespace modem_test {

// kind "clock_grid": ClockGrid (state + advance + finish) against analysis/rx_v1.py sample_clock on stored matched-filter streams (a real burst, synthetic
// bursts at applied offsets across the range incl. both grid edges, near ties, the fewer-than-30-pilots skip). Bounds: costs 1e-5 relative; the argmin
// identical except float32 ties (the two costs within 1e-6 relative, cpp/tools/tie_rule.h clock_grid_argmin, counted); the estimate within 0.05 ppm
// without a tie (7.5 ppm, half a grid step, with one); clock_grid_pick on the Python costs equal to the Python estimate; the stored real burst within the
// 0.5 ppm of the stage vectors; the result bit-identical for a split of the stream into 1000-sample blocks and for 1-sample blocks (one case).
void check_clock_grid(const JsonValue& root, const char* path);

}  // namespace modem_test

#endif
