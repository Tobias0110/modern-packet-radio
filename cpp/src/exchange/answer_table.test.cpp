// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "exchange/answer_table.h"

#include <cstdio>
#include <cstring>

#include "base/error_or.h"
#include "frame/header.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

namespace {

static constexpr DeviceSampleCount EXPIRY(1000);

DeviceSample at(int64_t t) { return DeviceSample(t); }

Header from(const char* base, uint8_t ssid, uint16_t seq) {
    Header h = header_defaults();
    for (int32_t i = 0; i < CALLSIGN_FIELD_LEN; i++)
        h.source.bytes[i] = i < static_cast<int32_t>(strlen(base)) ? static_cast<uint8_t>(base[i]) : static_cast<uint8_t>(' ');
    h.src_ssid = SsidCode(ssid);
    h.seq = seq;
    return h;
}

}  // namespace

static TestSuite answer_table_suite("AnswerTable", [](Tester& it) {
    it("the capacity is 1 to ANSWER_TABLE_MAX_CAPACITY and a new table holds nothing", [] {
        expect_error("capacity 0", ErrorCode::SIZE_OUT_OF_RANGE, AnswerTable::create(0));
        expect_error("capacity above the maximum", ErrorCode::SIZE_OUT_OF_RANGE, AnswerTable::create(ANSWER_TABLE_MAX_CAPACITY + 1));
        AnswerTable t = assert_ok("table of 4", AnswerTable::create(4));
        expect_equals("t.capacity()", 4, t.capacity());
        expect_equals("no live entry", 0, t.live(at(0), EXPIRY));
        expect_true("an empty table contains nothing", !t.contains(from("OE3AAA", 0, 7), at(0), EXPIRY));
    });
    it("an answered burst is found by its full source call and sequence, not by another SSID, base or sequence", [] {
        AnswerTable t = assert_ok("table of 4", AnswerTable::create(4));
        t.record(from("OE3AAA", 1, 7), at(100), EXPIRY);
        expect_true("same call and sequence", t.contains(from("OE3AAA", 1, 7), at(200), EXPIRY));
        expect_true("same base, no SSID", !t.contains(from("OE3AAA", 0, 7), at(200), EXPIRY));
        expect_true("same base, SSID 2", !t.contains(from("OE3AAA", 2, 7), at(200), EXPIRY));
        expect_true("another base", !t.contains(from("OE3AAB", 1, 7), at(200), EXPIRY));
        expect_true("another sequence", !t.contains(from("OE3AAA", 1, 8), at(200), EXPIRY));
    });
    it("the next answered burst of the same source replaces its entry", [] {
        AnswerTable t = assert_ok("table of 4", AnswerTable::create(4));
        t.record(from("OE3AAA", 0, 7), at(100), EXPIRY);
        t.record(from("OE3AAA", 0, 8), at(300), EXPIRY);
        expect_true("the old sequence is gone", !t.contains(from("OE3AAA", 0, 7), at(300), EXPIRY));
        expect_true("the new sequence is there", t.contains(from("OE3AAA", 0, 8), at(300), EXPIRY));
        expect_equals("one entry for one source", 1, t.live(at(300), EXPIRY));
        expect_equals("nothing evicted", 0, t.evicted());
    });
    it("an entry older than the expiry counts as absent, and an entry exactly at the expiry is still present", [] {
        AnswerTable t = assert_ok("table of 4", AnswerTable::create(4));
        t.record(from("OE3AAA", 0, 7), at(100), EXPIRY);
        expect_true("now - end = expiry", t.contains(from("OE3AAA", 0, 7), at(100) + EXPIRY, EXPIRY));
        expect_true("now - end = expiry + 1", !t.contains(from("OE3AAA", 0, 7), at(101) + EXPIRY, EXPIRY));
        expect_equals("no live entry after the expiry", 0, t.live(at(101) + EXPIRY, EXPIRY));
    });
    it("a full table takes an expired entry first, and replaces the entry written longest ago only when all are live", [] {
        AnswerTable t = assert_ok("table of 2", AnswerTable::create(2));
        t.record(from("OE3AAA", 0, 1), at(0), EXPIRY);
        t.record(from("OE3BBB", 0, 2), at(900), EXPIRY);
        t.record(from("OE3CCC", 0, 3), at(1500), EXPIRY);   // OE3AAA (end 0) has expired at 1500: its entry is reused
        expect_equals("nothing live was evicted", 0, t.evicted());
        expect_true("OE3BBB kept", t.contains(from("OE3BBB", 0, 2), at(1500), EXPIRY));
        expect_true("OE3CCC entered", t.contains(from("OE3CCC", 0, 3), at(1500), EXPIRY));
        t.record(from("OE3DDD", 0, 4), at(1600), EXPIRY);   // both live: OE3BBB was written before OE3CCC
        expect_equals("one live entry evicted", 1, t.evicted());
        expect_true("OE3BBB replaced", !t.contains(from("OE3BBB", 0, 2), at(1600), EXPIRY));
        expect_true("OE3CCC kept", t.contains(from("OE3CCC", 0, 3), at(1600), EXPIRY));
        expect_true("OE3DDD entered", t.contains(from("OE3DDD", 0, 4), at(1600), EXPIRY));
    });
    it("a table of 256 entries holds 256 sources and evicts in write order", [] {
        AnswerTable t = assert_ok("table of 256", AnswerTable::create(ANSWER_TABLE_MAX_CAPACITY));
        char base[16];
        for (int32_t i = 0; i < ANSWER_TABLE_MAX_CAPACITY + 3; i++) {
            snprintf(base, sizeof base, "S%05d", i);
            t.record(from(base, 0, static_cast<uint16_t>(i)), at(i), DeviceSampleCount(1000000));
        }
        expect_equals("three evicted", 3, t.evicted());
        expect_equals("all live", ANSWER_TABLE_MAX_CAPACITY, t.live(at(ANSWER_TABLE_MAX_CAPACITY + 3), DeviceSampleCount(1000000)));
        snprintf(base, sizeof base, "S%05d", 2);
        expect_true("the third source written is gone", !t.contains(from(base, 0, 2), at(300), DeviceSampleCount(1000000)));
        snprintf(base, sizeof base, "S%05d", 3);
        expect_true("the fourth is kept", t.contains(from(base, 0, 3), at(300), DeviceSampleCount(1000000)));
    });
});
