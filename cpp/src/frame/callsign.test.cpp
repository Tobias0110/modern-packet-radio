// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Callsign (cpp-style-guide.md 3.8 section 2.5; task 0095 E.1): the hand-written == and != compare all eight bytes as they are.
#include "frame/callsign.h"

#include <cstdint>
#include <cstring>
#include <string>
#include <type_traits>

#include "test_framework.h"

using namespace modem;
using namespace test_framework;

static_assert(sizeof(Callsign) == CALLSIGN_FIELD_LEN, "a Callsign is the eight bytes of the field");
static_assert(std::is_trivially_copyable<Callsign>::value, "a Callsign is plain data");

namespace {

Callsign call(const char* field) {   // exactly CALLSIGN_FIELD_LEN characters
    Callsign c;
    memcpy(c.bytes, field, CALLSIGN_FIELD_LEN);
    return c;
}

}  // namespace

static TestSuite callsign_suite("Callsign", [](Tester& it) {
    it("two callsigns are equal when all eight bytes are, and a difference in any byte makes them unequal", [] {
        const Callsign a = call("OE3TEC  ");
        expect_true("a == a copy", a == call("OE3TEC  "));
        expect_true("!(a != a copy)", !(a != call("OE3TEC  ")));
        for (int32_t i = 0; i < CALLSIGN_FIELD_LEN; i++) {
            Callsign b = a;
            b.bytes[i] = static_cast<uint8_t>(b.bytes[i] ^ 0x01);
            expect_true("byte " + std::to_string(i) + " differs: !=", a != b);
            expect_true("byte " + std::to_string(i) + " differs: not ==", !(a == b));
        }
        expect_true("no case folding: oe3tec is another call", call("oe3tec  ") != a);
        expect_true("no stripping: a leading space is another call", call(" OE3TEC ") != a);
    });
});
