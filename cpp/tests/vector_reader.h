// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Vector reader for the C++ TEST code only (never linked into the module): readers of the raw little-endian sample files of sim/vectors/
// (.f32, .cf32 = interleaved float32 re/im, .f64) and hex strings; the JSON reader is json_reader.h (included here for the vector checkers).
// Errors: ErrorCode::TEST_ARGUMENT_OUT_OF_RANGE (a file that cannot be read, a size that is not a multiple of the element, bad hex).
#ifndef MODEM_TESTS_VECTOR_READER_H
#define MODEM_TESTS_VECTOR_READER_H

#include <complex>
#include <cstdint>

#include "base/buffer.h"
#include "base/error_or.h"
#include "base/string.h"
#include "json_reader.h"

namespace modem_test {

using modem::Buffer;
using modem::ErrorOr;
using modem::String;

ErrorOr<Buffer<float>> read_f32(const char* path);
ErrorOr<Buffer<double>> read_f64(const char* path);
ErrorOr<Buffer<std::complex<float>>> read_cf32(const char* path);

// Hex string ("0a1b...") -> bytes; error on odd length or a non-hex character.
ErrorOr<Buffer<uint8_t>> hex_to_bytes(const String& hex);

}  // namespace modem_test

#endif
