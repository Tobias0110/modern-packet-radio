// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "fec/conv_encoder.h"

#include "base/check.h"
#include "base/error_or.h"
#include "base/span.h"
#include "modem_constants.h"

namespace modem {

namespace {

// parity of the 7 low bits of x
uint32_t parity7(uint32_t x) {
    x &= 0x7Fu;
    x ^= x >> 4;
    x ^= x >> 2;
    x ^= x >> 1;
    return x & 1u;
}

}  // namespace

// modem/fec.py conv_encode. The register holds the previous CONV_TAIL inputs (u[t-1] in bit 5 ... u[t-6] in bit 0); the MSB of a
// generator acts on the newest bit u[t], the LSB on u[t-6], so the generator is applied to (u[t] << 6) | register.
ErrorOr<void> conv_encode(Span<const uint8_t> info, Span<uint8_t> coded) {
    const ptrdiff_t k = info.size();
    if (k < 1)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("conv_encode: %td info bits", k)};
    // impossible by construction: the only caller (CodewordEncoder::encode_codeword) slices coded with 2 * (k + CONV_TAIL) from the same k
    if (coded.size() != 2 * (k + CONV_TAIL))
        fatal("conv_encode: output size is not 2 * (k + CONV_TAIL)");
    uint32_t reg = 0;
    for (ptrdiff_t t = 0; t < k + CONV_TAIL; t++) {
        uint32_t u = 0;
        if (t < k) {
            if (info[t] > 1)
                return Error{ErrorCode::INVALID_BIT, String::format("conv_encode: info bit %td has the value %u", t, static_cast<unsigned>(info[t]))};
            u = info[t];
        }
        const uint32_t window = (u << CONV_TAIL) | reg;
        coded[2 * t] = static_cast<uint8_t>(parity7(window & CONV_G[0]));
        coded[2 * t + 1] = static_cast<uint8_t>(parity7(window & CONV_G[1]));
        reg = window >> 1;
    }
    return {};
}

}  // namespace modem
