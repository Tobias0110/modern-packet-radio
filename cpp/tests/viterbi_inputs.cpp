// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "viterbi_inputs.h"

namespace modem_test {

uint32_t TestRng::next() {
    state ^= state >> 12;
    state ^= state << 25;
    state ^= state >> 27;
    return static_cast<uint32_t>((state * 0x2545F4914F6CDD1DULL) >> 32);
}

int32_t TestRng::below(int32_t n) { return static_cast<int32_t>(next() % static_cast<uint32_t>(n)); }

void fill_soft(TestRng& rng, int32_t input_class, modem::Span<int8_t> soft) {
    for (ptrdiff_t i = 0; i < soft.size(); i++) {
        int32_t v = 0;
        switch (input_class) {
        case 0: v = rng.below(256) - 128; break;
        case 1: v = (rng.next() & 1) ? 127 : -127; break;
        case 2: v = rng.below(8) == 0 ? ((rng.next() & 1) ? 127 : -127) : 0; break;
        case 3: v = (i & 1) ? -127 : 127; break;
        case 4: {
            const int32_t k = rng.below(4);
            v = k == 0 ? -128 : (k == 1 ? 127 : (k == 2 ? rng.below(256) - 128 : 0));
            break;
        }
        default: v = rng.below(20) == 0 ? 0 : ((rng.next() & 1) ? 1 : -1) * (1 + rng.below(127)); break;
        }
        soft[i] = static_cast<int8_t>(v);
    }
}

const char* soft_class_name(int32_t input_class) {
    static const char* const NAMES[SOFT_CLASSES] = {"uniform", "randsign", "sparse", "alt", "extra", "noisy"};
    return input_class >= 0 && input_class < SOFT_CLASSES ? NAMES[input_class] : "?";
}

}  // namespace modem_test
