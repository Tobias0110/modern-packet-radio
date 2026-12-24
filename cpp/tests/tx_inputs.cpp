// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "tx_inputs.h"

namespace modem_test {

void fill_user_gen(uint32_t seed, modem::Span<uint8_t> out) {
    uint32_t x = seed;
    for (ptrdiff_t i = 0; i < out.size(); i++) {
        x ^= x << 13;
        x ^= x >> 17;
        x ^= x << 5;
        out[i] = static_cast<uint8_t>(x & 0xFF);
    }
}

}  // namespace modem_test
