// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Random soft-value inputs for the Viterbi tests and tools (test code only): a small xorshift64* generator and the reduced input
// classes of task 0068 (analysis/viterbi_wrap_0068_core.c has the full 10 classes; item 5a runs those).
#ifndef MODEM_TESTS_VITERBI_INPUTS_H
#define MODEM_TESTS_VITERBI_INPUTS_H

#include <cstdint>

#include "base/span.h"

namespace modem_test {

struct TestRng {   // xorshift64*; state must not be 0
    uint64_t state;
    uint32_t next();
    int32_t below(int32_t n);   // 0 .. n-1
};

static constexpr int32_t SOFT_CLASSES = 6;

// 0 uniform int8 incl. -128, 1 random +-127, 2 zeros with sparse +-127, 3 alternating +127 / -127,
// 4 mostly -128 / 127 / 0, 5 a noisy codeword: random signs with magnitudes 1..127 and 5 % zeros
void fill_soft(TestRng& rng, int32_t input_class, modem::Span<int8_t> soft);

const char* soft_class_name(int32_t input_class);

}  // namespace modem_test

#endif
