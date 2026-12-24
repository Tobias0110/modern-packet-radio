// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// JSON reader for the C++ TEST code only (never linked into the module; task 0083 item E, split out of vector_reader): reads the vector files
// (sim/vectors/**/*.json, sim/interleaver_vectors.json, cpp/tests/vectors/*.json) and cpp/generated/error_codes.json (the ErrorCode drift test).
// Its own suite: cpp/tests/json_reader.test.cpp. No JSON library; iterative parser (no recursion), nesting up to 64 levels.
// Accepted: RFC 8259 JSON (objects, arrays, strings with the escapes \" \\ \/ \b \f \n \r \t \uXXXX, numbers, true, false, null) plus the
// three tokens Python's json module writes for non-finite floats: NaN, Infinity, -Infinity. \uXXXX above 0x7F is an error (ErrorCode::TEST_NOT_SUPPORTED: the readers are ASCII only, task 0087 A.6).
// Malformed input (and a file that cannot be read) gives an error value with ErrorCode::TEST_ARGUMENT_OUT_OF_RANGE and the position, never an
// abort; reading a value as the wrong type (as_number() of a string, ...) is a programming error of the test and aborts.
#ifndef MODEM_TESTS_JSON_READER_H
#define MODEM_TESTS_JSON_READER_H

#include <cstdint>

#include "base/buffer.h"
#include "base/error_or.h"
#include "base/string.h"

namespace modem_test {

using modem::Buffer;
using modem::ErrorOr;
using modem::String;

enum class JsonType : uint8_t { INVALID, NULL_VALUE, BOOLEAN, NUMBER, STRING, ARRAY, OBJECT };

struct JsonNode {
    JsonType type;
    int32_t first_child;    // -1: none (arrays and objects)
    int32_t last_child;
    int32_t next_sibling;   // -1: last
    int32_t count;          // children of arrays and objects
    int32_t key_start;      // object members: the key (raw text in the file buffer, without quotes)
    int32_t key_length;
    int32_t text_start;     // strings: raw text without quotes (escapes not resolved)
    int32_t text_length;
    double number;          // numbers and booleans (1 / 0)
};

class JsonDocument;

// A light handle on one node; an INVALID handle is returned for missing keys / indices (check with is_valid()).
class JsonValue {
public:
    JsonValue(const JsonDocument* document, int32_t index) : m_document(document), m_index(index) {}
    bool is_valid() const;
    JsonType type() const;
    int32_t count() const;                   // arrays and objects
    JsonValue at(int32_t i) const;           // array element (linear walk)
    JsonValue get(const char* key) const;    // object member
    JsonValue member_value(int32_t i) const; // object member by position
    String member_key(int32_t i) const;
    double as_number() const;                // aborts on a wrong type
    int64_t as_int() const;                  // aborts unless an integral number
    bool as_bool() const;
    String as_string() const;                // escapes resolved

private:
    const JsonNode& node() const;
    const JsonDocument* m_document;
    int32_t m_index;
};

class JsonDocument {
public:
    static ErrorOr<JsonDocument> parse_file(const char* path);
    static ErrorOr<JsonDocument> parse_text(const char* text, int32_t length);
    JsonDocument(JsonDocument&& other);
    JsonDocument(const JsonDocument&) = delete;
    JsonDocument& operator=(const JsonDocument&) = delete;
    JsonDocument& operator=(JsonDocument&&) = delete;
    JsonValue root() const { return JsonValue(this, 0); }
    const JsonNode& node(int32_t index) const { return m_nodes[index]; }
    const char* text() const { return reinterpret_cast<const char*>(m_text.data()); }

private:
    JsonDocument(Buffer<uint8_t>&& text, Buffer<JsonNode>&& nodes) : m_text(std::move(text)), m_nodes(std::move(nodes)) {}
    ErrorOr<void> parse();
    Buffer<uint8_t> m_text;      // file contents plus a NUL
    Buffer<JsonNode> m_nodes;
};

// Whole file into a buffer (plus a trailing NUL that is not counted when `with_nul` is false).
ErrorOr<Buffer<uint8_t>> read_file(const char* path, bool with_nul);

}  // namespace modem_test

#endif
