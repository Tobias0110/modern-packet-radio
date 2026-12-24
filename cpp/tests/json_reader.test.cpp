// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The JSON reader of the tests (json_reader.h; task 0083 item E): valid documents, every escape, numbers up to the extremes the vector files
// use, literals, whitespace, every error path, and every JSON file the C++ tests read. The first three tests were the JSON part of the
// VectorReader suite (task 0082).
#include "json_reader.h"

#include <cmath>
#include <cstring>
#include <filesystem>
#include <string>
#include <vector>

#include "test_framework.h"

using namespace modem_test;
using namespace test_framework;
using modem::ErrorCode;

namespace {

ErrorOr<JsonDocument> parse_result(const std::string& text) {
    return JsonDocument::parse_text(text.c_str(), static_cast<int32_t>(text.size()));
}

JsonDocument parse(const std::string& text) {
    return assert_ok("parse " + text, parse_result(text));
}

std::string text(const String& s) {
    return std::string(s.chars(), static_cast<size_t>(s.length()));
}

}  // namespace

static TestSuite json_reader_suite("JsonReader", [](Tester& it) {
    it("objects, arrays, literals, nested and empty containers are read with their keys and order", [] {
        const JsonDocument d = parse(" {\"a\": [1, -2.5e1, true, null, \"x\\\"y\\u0041\"], \"b\": {}, \"c\": [], \"d\": {\"e\": 7}} ");
        const JsonValue a = d.root().get("a");
        assert_true("a is an array", a.type() == JsonType::ARRAY);
        assert_equals("a has five elements", 5, a.count());
        expect_equals("a[0] as an integer", 1, a.at(0).as_int());
        expect_near("a[1]: -2.5e1 exactly", -25.0, a.at(1).as_number(), 0.0);
        expect_true("a[2] is true", a.at(2).as_bool());
        expect_true("a[3] is null", a.at(3).type() == JsonType::NULL_VALUE);
        expect_equals("a[4] with its escapes resolved", std::string("x\"yA"), text(a.at(4).as_string()));
        expect_true("a[5] does not exist", !a.at(5).is_valid());
        expect_equals("the empty object b has no members", 0, d.root().get("b").count());
        expect_equals("the empty array c has no elements", 0, d.root().get("c").count());
        expect_equals("the nested member d.e", 7, d.root().get("d").get("e").as_int());
        expect_true("a missing key gives an invalid value", !d.root().get("missing").is_valid());
        expect_equals("the fourth member's key", std::string("d"), text(d.root().member_key(3)));
    });
    it("malformed documents are errors", [] {
        // the eight cases of the old VectorReader suite; every error path has its own test below
        const char* cases[] = {"", "[1,]", "[1 2]", "{\"a\" 1}", "{\"a\": 1", "[1] x", "[\"open]", "{1: 2}"};
        for (const char* c : cases)
            expect_true(std::string("\"") + c + "\" does not parse", parse_result(c).is_error());
    });
    it("the repository vector files are read with their values", [] {
        // sim/interleaver_vectors.json: first entries of the n = 16 permutation (sim/interleaver.py)
        const JsonDocument il = assert_ok("parse sim/interleaver_vectors.json", JsonDocument::parse_file("sim/interleaver_vectors.json"));
        const JsonValue first = il.root().get("vectors").get("16").get("first16");
        const int32_t want[16] = {0, 8, 11, 5, 4, 7, 15, 3, 2, 1, 12, 13, 6, 14, 10, 9};
        assert_equals("first16 has 16 entries", 16, first.count());
        for (int32_t i = 0; i < 16; i++)
            expect_equals("entry " + std::to_string(i) + " of the n = 16 permutation", want[i], first.at(i).as_int());
        const JsonDocument rx = assert_ok("parse sim/vectors/stages/rx_stages.json", JsonDocument::parse_file("sim/vectors/stages/rx_stages.json"));
        expect_equals("info bits K of the first Viterbi case", 64, rx.root().get("viterbi").at(0).get("K").as_int());
        expect_equals("soft values of the first Viterbi case", 140, rx.root().get("viterbi").at(0).get("llr").count());
        expect_no_error("parse sim/vectors/pack/vectors.json", JsonDocument::parse_file("sim/vectors/pack/vectors.json"));
        expect_no_error("parse sim/vectors/stages/tx_stages.json", JsonDocument::parse_file("sim/vectors/stages/tx_stages.json"));
    });
    it("every JSON file the C++ tests read parses", [] {
        std::vector<std::string> files = {"sim/interleaver_vectors.json", "cpp/generated/error_codes.json"};
        for (const char* dir : {"cpp/tests/vectors", "sim/vectors"})
            for (const auto& entry : std::filesystem::recursive_directory_iterator(dir))
                if (entry.path().extension() == ".json")
                    files.push_back(entry.path().generic_string());
        assert_true("found the vector files (run from the repository root)", files.size() > 20);
        for (const std::string& f : files)
            expect_no_error("parse " + f, JsonDocument::parse_file(f.c_str()));
    });
    it("a \\u escape above 0x7F is an error with its own code, in a value and in a key (task 0087 A.6)", [] {
        for (const char* c : {"\"\\u0080\"", "[\"a\\u00e9\"]", "[\"\\u00E9\"]", "{\"k\": \"\\u20ac\"}", "{\"k\\u00e9\": 1}", "[\"\\uFFFF\"]"})
            expect_error(std::string("\"") + c + "\"", ErrorCode::TEST_NOT_SUPPORTED, parse_result(c));
        auto bad = parse_result("[1, \"a\\u00e9\"]");
        assert_true("an escape above 0x7F is an error", bad.is_error());
        expect_equals("message with the code and the position of the backslash", std::string("TEST_NOT_SUPPORTED: \\u escape above 0x7F at 6"),
                      text(bad.error().message()));
        expect_true("\\u007F and \\u0000 are still accepted", !parse_result("[\"\\u007F\\u0000\"]").is_error());
        auto bad_hex = parse_result("\"\\u00eg\"");
        assert_true("a bad hex digit is an error", bad_hex.is_error());
        expect_equals("a bad hex digit stays a bad escape", ErrorCode::TEST_ARGUMENT_OUT_OF_RANGE, bad_hex.error().code());
    });
    it("every string escape is resolved", [] {
        const JsonDocument d = parse("[\"\\\" \\\\ \\/ \\b \\f \\n \\r \\t \\u0041\\u007e\", \"\\u007F\", \"\"]");
        expect_equals("the eight short escapes and two \\u escapes below 0x80", std::string("\" \\ / \b \f \n \r \t A~"), text(d.root().at(0).as_string()));
        expect_equals("\\u007F, the last ASCII character, is read", std::string("\x7f"), text(d.root().at(1).as_string()));
        expect_equals("the empty string", std::string(""), text(d.root().at(2).as_string()));
    });
    it("numbers are read exactly, including the extremes the vector files use", [] {
        const JsonDocument d = parse("[0, -0, 7, -25, 1.5, -2.5e1, 1E3, 1e-3, 2.5E+2, 123456789012, 1e+300, 9.159607357778013e-29, "
                                     "1.7976931348623157e308, 5e-324]");
        const double want[] = {0.0, -0.0, 7.0, -25.0, 1.5, -25.0, 1000.0, 1e-3, 250.0, 123456789012.0, 1e300, 9.159607357778013e-29,
                               1.7976931348623157e308, 5e-324};
        assert_equals("fourteen numbers", 14, d.root().count());
        for (int32_t i = 0; i < 14; i++)
            expect_near("number " + std::to_string(i) + " bit for bit", want[i], d.root().at(i).as_number(), 0.0);
        expect_true("-0 keeps its sign", std::signbit(d.root().at(1).as_number()));
        expect_equals("the largest integer of the vector files", 123456789012, d.root().at(9).as_int());
    });
    it("Python's NaN, Infinity and -Infinity are read as non-finite numbers", [] {
        const JsonDocument d = parse("{\"n\": NaN, \"p\": Infinity, \"m\": -Infinity}");
        expect_true("NaN", std::isnan(d.root().get("n").as_number()));
        expect_true("Infinity", std::isinf(d.root().get("p").as_number()) && d.root().get("p").as_number() > 0);
        expect_true("-Infinity", std::isinf(d.root().get("m").as_number()) && d.root().get("m").as_number() < 0);
    });
    it("true, false and null are literals, and whitespace between tokens is ignored", [] {
        const JsonDocument d = parse("\t\r\n [ true ,\n\tfalse\r\n, null ] \n");
        expect_true("true", d.root().at(0).as_bool());
        expect_true("false", !d.root().at(1).as_bool());
        expect_true("null", d.root().at(2).type() == JsonType::NULL_VALUE);
        expect_true("a bare literal is a document", parse("null").root().type() == JsonType::NULL_VALUE);
    });
    it("nesting up to 64 levels is read, deeper nesting is an error", [] {
        const JsonDocument d = parse(std::string(64, '[') + std::string(64, ']'));
        expect_equals("the outermost of 64 nested arrays holds one element", 1, d.root().count());
        expect_error("65 levels", ErrorCode::TEST_ARGUMENT_OUT_OF_RANGE, parse_result(std::string(65, '[') + std::string(65, ']')));
    });
    it("an unexpected end of the text is an error", [] {
        for (const char* c : {"", "   ", "[", "[1,", "{\"a\":", "{\"a\""})
            expect_error(std::string("\"") + c + "\"", ErrorCode::TEST_ARGUMENT_OUT_OF_RANGE, parse_result(c));
    });
    it("a token that starts no value is an error", [] {
        for (const char* c : {"[1,]", "[,1]", "tru", "nul", "fals", "[undefined]", "{1: 2}", "{\"a\" 1}", "'a'", "]"})
            expect_error(std::string("\"") + c + "\"", ErrorCode::TEST_ARGUMENT_OUT_OF_RANGE, parse_result(c));
    });
    it("a bad escape or a raw control character in a string is an error", [] {
        for (const char* c : {"\"\\x\"", "\"\\u12G4\"", "\"\\u12\"", "\"\\", "{\"k\\q\": 1}", "\"tab\there\"", "\"line\nbreak\""})
            expect_error(std::string("\"") + c + "\"", ErrorCode::TEST_ARGUMENT_OUT_OF_RANGE, parse_result(c));
    });
    it("a number outside the JSON grammar is an error", [] {
        for (const char* c : {"01", "1.", ".5", "+1", "1e", "1e+", "-", "-a", "0x10", "nan", "inf", "infinity", "1.5.2", "--1"})
            expect_error(std::string("\"") + c + "\"", ErrorCode::TEST_ARGUMENT_OUT_OF_RANGE, parse_result(c));
    });
    it("text after the document is an error", [] {
        for (const char* c : {"[1] x", "{} {}", "1 2", "NaNx", "truex", "\"a\"\"b\""})
            expect_error(std::string("\"") + c + "\"", ErrorCode::TEST_ARGUMENT_OUT_OF_RANGE, parse_result(c));
    });
    it("an unclosed or wrongly closed container or string is an error", [] {
        for (const char* c : {"[1", "{\"a\": 1", "[\"open]", "[1}", "{\"a\": 1]", "[[1]", "\"open"})
            expect_error(std::string("\"") + c + "\"", ErrorCode::TEST_ARGUMENT_OUT_OF_RANGE, parse_result(c));
    });
    it("an error names its cause and position, and parse_file adds the path", [] {
        auto bad = parse_result("[1, \"a\\x\"]");
        assert_true("a bad escape is an error", bad.is_error());
        expect_equals("message with the code and the position of the backslash", std::string("TEST_ARGUMENT_OUT_OF_RANGE: bad escape at 6"),
                      text(bad.error().message()));
        auto missing = JsonDocument::parse_file("cpp/tests/vectors/does_not_exist.json");
        assert_true("a file that cannot be opened is an error", missing.is_error());
        expect_equals("its code", ErrorCode::TEST_ARGUMENT_OUT_OF_RANGE, missing.error().code());
        expect_equals("its message", std::string("TEST_ARGUMENT_OUT_OF_RANGE: cannot open cpp/tests/vectors/does_not_exist.json"),
                      text(missing.error().message()));
    });
});
