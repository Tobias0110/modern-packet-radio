// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// JSON reader of the C++ tests (json_reader.h; task 0083 item E, split out of vector_reader.cpp).
#include "json_reader.h"

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <utility>

namespace modem_test {

using modem::Error;
using modem::ErrorCode;

namespace {

constexpr int32_t MAX_DEPTH = 64;

int32_t skip_space(const char* s, int32_t pos, int32_t n) {
    while (pos < n && (s[pos] == ' ' || s[pos] == '\n' || s[pos] == '\r' || s[pos] == '\t'))
        pos++;
    return pos;
}

int32_t hex_digit(char c) {
    if (c >= '0' && c <= '9')
        return c - '0';
    if (c >= 'a' && c <= 'f')
        return c - 'a' + 10;
    if (c >= 'A' && c <= 'F')
        return c - 'A' + 10;
    return -1;
}

// Results of scan_string below zero.
constexpr int32_t UNTERMINATED = -1;
constexpr int32_t BAD_ESCAPE = -2;
constexpr int32_t CONTROL_CHARACTER = -3;
constexpr int32_t UNSUPPORTED_ESCAPE = -4;   // \u above 0x7F: the test readers are ASCII only (task 0087 A.6)

// pos at the opening quote; returns the position after the closing quote, or UNTERMINATED / BAD_ESCAPE / CONTROL_CHARACTER / UNSUPPORTED_ESCAPE (RFC 8259 section 7:
// the escapes \" \\ \/ \b \f \n \r \t and \u with four hex digits; no raw character below 0x20). *where gets the position of a bad character.
int32_t scan_string(const char* s, int32_t pos, int32_t n, int32_t* where) {
    pos++;
    while (pos < n && s[pos] != '"') {
        *where = pos;
        const unsigned char c = static_cast<unsigned char>(s[pos]);
        if (c < 0x20)
            return CONTROL_CHARACTER;
        if (c == '\\') {
            if (pos + 1 >= n)
                return UNTERMINATED;
            const char e = s[pos + 1];
            if (e == 'u') {
                for (int32_t k = 2; k <= 5; k++)
                    if (pos + k >= n || hex_digit(s[pos + k]) < 0)
                        return BAD_ESCAPE;
                int32_t code = 0;
                for (int32_t k = 2; k <= 5; k++)
                    code = 16 * code + hex_digit(s[pos + k]);
                if (code >= 0x80)
                    return UNSUPPORTED_ESCAPE;
                pos += 6;
                continue;
            }
            if (strchr("\"\\/bfnrt", e) == nullptr || e == '\0')
                return BAD_ESCAPE;
            pos += 2;
            continue;
        }
        pos++;
    }
    return pos < n ? pos + 1 : UNTERMINATED;
}

bool literal_at(const char* s, int32_t pos, int32_t n, const char* word) {
    const int32_t length = static_cast<int32_t>(strlen(word));
    return pos + length <= n && memcmp(s + pos, word, static_cast<size_t>(length)) == 0;
}

bool is_digit(char c) { return c >= '0' && c <= '9'; }

// Length of the number at pos (RFC 8259 section 6: -?(0|[1-9][0-9]*)(.[0-9]+)?([eE][+-]?[0-9]+)?, or Python's NaN, Infinity, -Infinity);
// 0 when there is none.
int32_t number_length(const char* s, int32_t pos, int32_t n) {
    if (literal_at(s, pos, n, "NaN"))
        return 3;
    if (literal_at(s, pos, n, "Infinity"))
        return 8;
    if (literal_at(s, pos, n, "-Infinity"))
        return 9;
    int32_t p = pos;
    if (p < n && s[p] == '-')
        p++;
    if (p >= n || !is_digit(s[p]))
        return 0;
    if (s[p] == '0')
        p++;
    else
        while (p < n && is_digit(s[p]))
            p++;
    if (p < n && s[p] == '.') {
        p++;
        if (p >= n || !is_digit(s[p]))
            return 0;
        while (p < n && is_digit(s[p]))
            p++;
    }
    if (p < n && (s[p] == 'e' || s[p] == 'E')) {
        p++;
        if (p < n && (s[p] == '+' || s[p] == '-'))
            p++;
        if (p >= n || !is_digit(s[p]))
            return 0;
        while (p < n && is_digit(s[p]))
            p++;
    }
    return p - pos;
}

const char* string_problem(int32_t result) {
    return result == BAD_ESCAPE ? "bad escape"
           : result == CONTROL_CHARACTER ? "control character"
           : result == UNSUPPORTED_ESCAPE ? "\\u escape above 0x7F"
                                          : "unterminated string";
}

ErrorCode string_code(int32_t result) {
    return result == UNSUPPORTED_ESCAPE ? ErrorCode::TEST_NOT_SUPPORTED : ErrorCode::TEST_ARGUMENT_OUT_OF_RANGE;
}

}  // namespace

ErrorOr<Buffer<uint8_t>> read_file(const char* path, bool with_nul) {
    FILE* f = fopen(path, "rb");
    if (f == nullptr)
        return Error{ErrorCode::TEST_ARGUMENT_OUT_OF_RANGE, String::format("cannot open %s", path)};
    fseek(f, 0, SEEK_END);
    const long size = ftell(f);
    fseek(f, 0, SEEK_SET);
    if (size < 0) {
        fclose(f);
        return Error{ErrorCode::TEST_ARGUMENT_OUT_OF_RANGE, String::format("cannot size %s", path)};
    }
    auto buffer = Buffer<uint8_t>::create(size + (with_nul ? 1 : 0));
    if (buffer.is_error()) {
        fclose(f);
        return buffer.release_error();
    }
    Buffer<uint8_t> data = buffer.release_value();
    const size_t got = size > 0 ? fread(data.data(), 1, static_cast<size_t>(size), f) : 0;
    fclose(f);
    if (got != static_cast<size_t>(size))
        return Error{ErrorCode::TEST_ARGUMENT_OUT_OF_RANGE, String::format("short read of %s", path)};
    return data;
}

// ---------------------------------------------------------------- JSON

ErrorOr<JsonDocument> JsonDocument::parse_file(const char* path) {
    auto text = read_file(path, true);
    if (text.is_error())
        return text.release_error();
    const ptrdiff_t length = text.value().size() - 1;
    auto nodes = Buffer<JsonNode>::create(length + 1);   // every value takes at least one character
    if (nodes.is_error())
        return nodes.release_error();
    JsonDocument document(text.release_value(), nodes.release_value());
    auto parsed = document.parse();
    if (parsed.is_error())
        return parsed.error().reword(String::from_chars(path, static_cast<int32_t>(strlen(path))));
    return document;
}

ErrorOr<JsonDocument> JsonDocument::parse_text(const char* text, int32_t length) {
    auto buffer = Buffer<uint8_t>::create(length + 1);
    if (buffer.is_error())
        return buffer.release_error();
    Buffer<uint8_t> copy = buffer.release_value();
    if (length > 0)
        memcpy(copy.data(), text, static_cast<size_t>(length));
    auto nodes = Buffer<JsonNode>::create(length + 1);
    if (nodes.is_error())
        return nodes.release_error();
    JsonDocument document(std::move(copy), nodes.release_value());
    auto parsed = document.parse();
    if (parsed.is_error())
        return parsed.release_error();
    return document;
}

JsonDocument::JsonDocument(JsonDocument&& other) : m_text(std::move(other.m_text)), m_nodes(std::move(other.m_nodes)) {}

// Iterative parser: a stack of the open containers; every value becomes one node linked to its parent.
ErrorOr<void> JsonDocument::parse() {
    const char* s = text();
    const int32_t n = static_cast<int32_t>(m_text.size() - 1);
    int32_t stack[MAX_DEPTH];
    int32_t depth = 0;
    int32_t count = 0;
    int32_t pos = 0;
    bool expect_value = true;
    bool just_opened = false;
    for (;;) {
        pos = skip_space(s, pos, n);
        if (!expect_value) {
            if (depth == 0) {
                if (pos != n)
                    return Error{ErrorCode::TEST_ARGUMENT_OUT_OF_RANGE, String::format("trailing text at %d", pos)};
                return {};
            }
            const JsonType parent_type = m_nodes[stack[depth - 1]].type;
            if (pos < n && s[pos] == ',') {
                pos++;
                expect_value = true;
                continue;
            }
            if (pos < n && ((s[pos] == ']' && parent_type == JsonType::ARRAY) || (s[pos] == '}' && parent_type == JsonType::OBJECT))) {
                pos++;
                depth--;
                continue;
            }
            return Error{ErrorCode::TEST_ARGUMENT_OUT_OF_RANGE, String::format("expected ',' or a closing bracket at %d", pos)};
        }
        if (pos >= n)
            return Error{ErrorCode::TEST_ARGUMENT_OUT_OF_RANGE, String::from_literal("unexpected end of text")};
        if (just_opened && (s[pos] == ']' || s[pos] == '}')) {   // empty array / object: closed by the branch above
            just_opened = false;
            expect_value = false;
            continue;
        }
        just_opened = false;
        int32_t key_start = -1;
        int32_t key_length = 0;
        if (depth > 0 && m_nodes[stack[depth - 1]].type == JsonType::OBJECT) {
            if (s[pos] != '"')
                return Error{ErrorCode::TEST_ARGUMENT_OUT_OF_RANGE, String::format("expected a key at %d", pos)};
            int32_t where = pos;
            const int32_t end = scan_string(s, pos, n, &where);
            if (end < 0)
                return Error{string_code(end), String::format("%s in a key at %d", string_problem(end), where)};
            key_start = pos + 1;
            key_length = end - pos - 2;
            pos = skip_space(s, end, n);
            if (pos >= n || s[pos] != ':')
                return Error{ErrorCode::TEST_ARGUMENT_OUT_OF_RANGE, String::format("expected ':' at %d", pos)};
            pos = skip_space(s, pos + 1, n);
            if (pos >= n)
                return Error{ErrorCode::TEST_ARGUMENT_OUT_OF_RANGE, String::from_literal("unexpected end of text")};
        }
        if (count >= m_nodes.size())
            return Error{ErrorCode::TEST_ARGUMENT_OUT_OF_RANGE, String::from_literal("too many values")};
        const int32_t index = count++;
        JsonNode& node = m_nodes[index];
        node.type = JsonType::INVALID;
        node.first_child = -1;
        node.last_child = -1;
        node.next_sibling = -1;
        node.count = 0;
        node.key_start = key_start;
        node.key_length = key_length;
        node.text_start = 0;
        node.text_length = 0;
        node.number = 0.0;
        if (depth > 0) {
            JsonNode& parent = m_nodes[stack[depth - 1]];
            if (parent.first_child < 0)
                parent.first_child = index;
            else
                m_nodes[parent.last_child].next_sibling = index;
            parent.last_child = index;
            parent.count++;
        }
        const char c = s[pos];
        if (c == '{' || c == '[') {
            if (depth == MAX_DEPTH)
                return Error{ErrorCode::TEST_ARGUMENT_OUT_OF_RANGE, String::from_literal("nesting too deep")};
            node.type = c == '{' ? JsonType::OBJECT : JsonType::ARRAY;
            stack[depth++] = index;
            pos++;
            just_opened = true;
            continue;
        }
        if (c == '"') {
            int32_t where = pos;
            const int32_t end = scan_string(s, pos, n, &where);
            if (end < 0)
                return Error{string_code(end), String::format("%s at %d", string_problem(end), where)};
            node.type = JsonType::STRING;
            node.text_start = pos + 1;
            node.text_length = end - pos - 2;
            pos = end;
        } else if (literal_at(s, pos, n, "true") || literal_at(s, pos, n, "false")) {
            node.type = JsonType::BOOLEAN;
            node.number = c == 't' ? 1.0 : 0.0;
            pos += c == 't' ? 4 : 5;
        } else if (literal_at(s, pos, n, "null")) {
            node.type = JsonType::NULL_VALUE;
            pos += 4;
        } else {
            const int32_t length = number_length(s, pos, n);
            if (length == 0)
                return Error{ErrorCode::TEST_ARGUMENT_OUT_OF_RANGE, String::format("bad value at %d", pos)};
            char* end = nullptr;
            node.number = strtod(s + pos, &end);   // reads exactly the checked text (the text after it is not part of a number)
            if (end != s + pos + length)
                return Error{ErrorCode::TEST_ARGUMENT_OUT_OF_RANGE, String::format("bad number at %d", pos)};
            node.type = JsonType::NUMBER;
            pos += length;
        }
        expect_value = false;
    }
}

const JsonNode& JsonValue::node() const {
    if (!is_valid())
        modem::fatal("JsonValue: access to a missing value");
    return m_document->node(m_index);
}

bool JsonValue::is_valid() const { return m_document != nullptr && m_index >= 0; }

JsonType JsonValue::type() const { return is_valid() ? node().type : JsonType::INVALID; }

int32_t JsonValue::count() const { return node().count; }

JsonValue JsonValue::at(int32_t i) const {
    int32_t child = node().first_child;
    for (int32_t k = 0; k < i && child >= 0; k++)
        child = m_document->node(child).next_sibling;
    return JsonValue(m_document, child);
}

JsonValue JsonValue::get(const char* key) const {
    if (type() != JsonType::OBJECT)
        return JsonValue(m_document, -1);
    const int32_t length = static_cast<int32_t>(strlen(key));
    for (int32_t child = node().first_child; child >= 0; child = m_document->node(child).next_sibling) {
        const JsonNode& c = m_document->node(child);
        if (c.key_length == length && memcmp(m_document->text() + c.key_start, key, static_cast<size_t>(length)) == 0)
            return JsonValue(m_document, child);
    }
    return JsonValue(m_document, -1);
}

JsonValue JsonValue::member_value(int32_t i) const { return at(i); }

String JsonValue::member_key(int32_t i) const {
    const JsonValue member = at(i);
    const JsonNode& c = member.node();
    return String::from_chars(m_document->text() + c.key_start, c.key_length);
}

double JsonValue::as_number() const {
    if (type() != JsonType::NUMBER)
        modem::fatal("JsonValue: not a number");
    return node().number;
}

int64_t JsonValue::as_int() const {
    const double v = as_number();
    const int64_t i = static_cast<int64_t>(v);
    if (static_cast<double>(i) != v)
        modem::fatal("JsonValue: not an integer");
    return i;
}

bool JsonValue::as_bool() const {
    if (type() != JsonType::BOOLEAN)
        modem::fatal("JsonValue: not a boolean");
    return node().number != 0.0;
}

String JsonValue::as_string() const {
    if (type() != JsonType::STRING)
        modem::fatal("JsonValue: not a string");
    const JsonNode& c = node();
    const char* raw = m_document->text() + c.text_start;
    auto buffer = Buffer<char>::create(c.text_length + 1);
    if (buffer.is_error())
        modem::fatal("JsonValue: out of memory");
    Buffer<char> out = buffer.release_value();
    int32_t length = 0;
    for (int32_t i = 0; i < c.text_length; i++) {
        char ch = raw[i];
        if (ch == '\\' && i + 1 < c.text_length) {
            const char e = raw[++i];
            if (e == 'n') ch = '\n';
            else if (e == 't') ch = '\t';
            else if (e == 'r') ch = '\r';
            else if (e == 'b') ch = '\b';
            else if (e == 'f') ch = '\f';
            else if (e == 'u' && i + 4 < c.text_length) {
                int32_t code = 0;
                for (int32_t k = 1; k <= 4; k++)
                    code = 16 * code + hex_digit(raw[i + k]);
                i += 4;
                ch = static_cast<char>(code);   // below 0x80: parse() refuses the others
            } else ch = e;   // \" \\ \/
        }
        out[length++] = ch;
    }
    return String::from_chars(out.data(), length);
}

}  // namespace modem_test
