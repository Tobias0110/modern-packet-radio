// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// SHA-256 (FIPS 180-4) for the TEST code only: the digests of sim/interleaver_vectors.json and of the vector files. Not part of the
// module.
#ifndef MODEM_TESTS_SHA256_H
#define MODEM_TESTS_SHA256_H

#include <cstdint>

#include "base/span.h"
#include "base/string.h"

namespace modem_test {

// 64 lower-case hex characters.
modem::String sha256_hex(modem::Span<const uint8_t> data);

}  // namespace modem_test

#endif
