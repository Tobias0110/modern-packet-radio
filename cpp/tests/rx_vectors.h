// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Vector checkers for the receive front end (task 0073): kind "fft" (tools/gen_cpp_rx_vectors.py). Test code only; called by vectors.test.cpp (suite Vectors).
// Later items of task 0073 add their kinds here (burst search, fine timing).
#ifndef MODEM_TESTS_RX_VECTORS_H
#define MODEM_TESTS_RX_VECTORS_H

#include "vector_reader.h"

namespace modem_test {

// kind "fft": Fft::forward / inverse / forward_zero_padded against np.fft on stored and xorshift-generated inputs; failures go
// through expect_*, the largest error relative to the output RMS is printed.
void check_fft(const JsonValue& root, const char* path);

// kind "rx_search" (task 0073 item 5c): decimator, power edges, ranking, rotator, matched filter, coarse map, fine cell, cells, refine,
// and the end-to-end vectors of sim/vectors/search/ and sim/vectors/stages/bursts.json read directly.
void check_rx_search(const JsonValue& root, const char* path);

// kind "rx_idle" (task 0074 item 4b): the fused decimating filter (taps, an xorshift stream, the stored sim/vectors/stages/idle_*_fused.cf32 from
// their input recordings), the gate statistic and the decisions of gates B and D, the edges and the candidates (idle_stages.json as it is, and the
// amp_noise cases of cpp/tests/vectors/rx_idle.json: noise only, statistics just below / above 0.20 and 0.17, edges near the stream ends).
void check_rx_idle(const JsonValue& root, const char* path);

// kind "rx_decode" (task 0075 item 3b): soft demapper, quantiser, payload and header decode chain against the Python integer path (cpp/tests/vectors/rx_decode.json and
// its side files, tools/gen_cpp_rx_decode_vectors.py), plus the stored real bursts of sim/vectors/stages/bursts.json; ties counted per kind (cpp/tools/tie_rule.h).
void check_rx_decode(const JsonValue& root, const char* path);

}  // namespace modem_test

#endif
