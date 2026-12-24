// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Vector checker for the gain / phase tracker (task 0075 item 3b, stage 15): kind "tracking" (tools/gen_cpp_tracking_vectors.py). Test code only; called by
// vectors.test.cpp.
#ifndef MODEM_TESTS_TRACKING_VECTORS_H
#define MODEM_TESTS_TRACKING_VECTORS_H

#include "vector_reader.h"

namespace modem_test {

// kind "tracking": PilotTracker against the stored sim/vectors/stages/rx_stages.json keys `track` (slow, wrap) and `half_window`, against the Python functions on the
// cases of the file (header and payload layouts, generated big pilot counts, the real equaliser outputs of sim/vectors/stages/bursts.json read from their files),
// and the block-split invariance (1-pilot blocks and random splits give bit-identical results). Bounds: gains 1e-5 relative to |g| at the stored symbols, noise
// variances and leave-one-out errors 1e-5 relative, rho 1e-5 relative; the decisions (ramp bin, static / local, half window, grid bin) must be identical except
// float32 ties (cpp/tools/tie_rule.h kinds ramp_argmax, global_argmax, half_window, static_local), which are counted and printed with the largest relative differences.
void check_tracking(const JsonValue& root, const char* path);

}  // namespace modem_test

#endif
