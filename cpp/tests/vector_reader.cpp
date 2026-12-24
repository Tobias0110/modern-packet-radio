// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "vector_reader.h"

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <utility>

namespace modem_test {

using modem::Error;
using modem::ErrorCode;

namespace {

int32_t hex_digit(char c) {
    if (c >= '0' && c <= '9')
        return c - '0';
    if (c >= 'a' && c <= 'f')
        return c - 'a' + 10;
    if (c >= 'A' && c <= 'F')
        return c - 'A' + 10;
    return -1;
}

// Raw little-endian file of `element_size`-byte elements: number of elements, an error when the size is not a multiple.
ErrorOr<ptrdiff_t> element_count(const Buffer<uint8_t>& raw, size_t element_size, const char* path) {
    if (static_cast<size_t>(raw.size()) % element_size != 0)
        return Error{ErrorCode::TEST_ARGUMENT_OUT_OF_RANGE, String::format("%s: %td bytes is not a multiple of %zu", path, raw.size(), element_size)};
    return static_cast<ptrdiff_t>(static_cast<size_t>(raw.size()) / element_size);
}

}  // namespace

ErrorOr<Buffer<float>> read_f32(const char* path) {
    auto raw = read_file(path, false);
    if (raw.is_error())
        return raw.release_error();
    auto count = element_count(raw.value(), sizeof(float), path);
    if (count.is_error())
        return count.release_error();
    auto out = Buffer<float>::create(count.value());
    if (out.is_error())
        return out.release_error();
    Buffer<float> values = out.release_value();
    if (values.size() > 0)
        memcpy(values.data(), raw.value().data(), static_cast<size_t>(raw.value().size()));
    return values;
}

ErrorOr<Buffer<double>> read_f64(const char* path) {
    auto raw = read_file(path, false);
    if (raw.is_error())
        return raw.release_error();
    auto count = element_count(raw.value(), sizeof(double), path);
    if (count.is_error())
        return count.release_error();
    auto out = Buffer<double>::create(count.value());
    if (out.is_error())
        return out.release_error();
    Buffer<double> values = out.release_value();
    if (values.size() > 0)
        memcpy(values.data(), raw.value().data(), static_cast<size_t>(raw.value().size()));
    return values;
}

ErrorOr<Buffer<std::complex<float>>> read_cf32(const char* path) {
    auto raw = read_file(path, false);
    if (raw.is_error())
        return raw.release_error();
    auto count = element_count(raw.value(), 2 * sizeof(float), path);
    if (count.is_error())
        return count.release_error();
    auto out = Buffer<std::complex<float>>::create(count.value());
    if (out.is_error())
        return out.release_error();
    Buffer<std::complex<float>> values = out.release_value();
    if (values.size() > 0)
        memcpy(static_cast<void*>(values.data()), raw.value().data(), static_cast<size_t>(raw.value().size()));
    return values;
}

ErrorOr<Buffer<uint8_t>> hex_to_bytes(const String& hex) {
    if (hex.length() % 2 != 0)
        return Error{ErrorCode::TEST_ARGUMENT_OUT_OF_RANGE, String::format("hex string of odd length %d", hex.length())};
    auto out = Buffer<uint8_t>::create(hex.length() / 2);
    if (out.is_error())
        return out.release_error();
    Buffer<uint8_t> bytes = out.release_value();
    for (int32_t i = 0; i < hex.length() / 2; i++) {
        const int32_t hi = hex_digit(hex[2 * i]);
        const int32_t lo = hex_digit(hex[2 * i + 1]);
        if (hi < 0 || lo < 0)
            return Error{ErrorCode::TEST_ARGUMENT_OUT_OF_RANGE, String::format("non-hex character near position %d", 2 * i)};
        bytes[i] = static_cast<uint8_t>(16 * hi + lo);
    }
    return bytes;
}

}  // namespace modem_test
