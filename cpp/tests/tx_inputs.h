// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Deterministic payload bytes for the TX frame tests (test code only): the "user_gen" of tools/gen_cpp_tx_vectors.py, an xorshift32
// (13, 17, 5) stream from a seed, byte = low 8 bits of the state. The same bytes are made by the Python generator.
#ifndef MODEM_TESTS_TX_INPUTS_H
#define MODEM_TESTS_TX_INPUTS_H

#include <cstdint>

#include "base/span.h"

namespace modem_test {

void fill_user_gen(uint32_t seed, modem::Span<uint8_t> out);

}  // namespace modem_test

#endif
