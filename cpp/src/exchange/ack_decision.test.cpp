// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Hand-written cases of the ACK decision: the order of the rules, the source address, the ACK header, the aborts. The cases generated from the
// Python reference (every branch, both answers, the SSID cases, whole exchanges against run_exchange) are kind "exchange" of the vector suite
// (tools/gen_cpp_exchange_vectors.py, cpp/tests/exchange_vectors.cpp).
#include "exchange/ack_decision.h"

#include <cmath>
#include <cstring>

#include "base/error_or.h"
#include "base/span.h"
#include "exchange/answer_table.h"
#include "exchange/settings.h"
#include "frame/payload.h"
#include "test_framework.h"
#include "modem_adapters.h"

using namespace modem;
using namespace test_framework;

namespace {

Span<const uint8_t> text(const char* t) { return Span<const uint8_t>(reinterpret_cast<const uint8_t*>(t), static_cast<ptrdiff_t>(strlen(t))); }

AddressHash hash_of(const char* t) { return assert_ok(std::string("callsign_hash of ") + t, callsign_hash(text(t))); }

void set_field(Callsign& field, const char* base) {
    const size_t n = strlen(base);
    for (size_t i = 0; i < CALLSIGN_FIELD_LEN; i++)
        field.bytes[i] = i < n ? static_cast<uint8_t>(base[i]) : static_cast<uint8_t>(' ');
}

// station OE3BBB with the primary OE3BBB and the aux call OE3BBB-1
Settings station() {
    Settings s{};
    s.acks_enabled = true;
    s.answer_header_only = true;
    s.n_local_calls = 2;
    set_field(s.local_calls[0].base, "OE3BBB");
    s.local_calls[0].address_hash = hash_of("OE3BBB");
    set_field(s.local_calls[1].base, "OE3BBB");
    s.local_calls[1].ssid_code = SsidCode(1);
    s.local_calls[1].address_hash = hash_of("OE3BBB-1");
    s.turnaround = DeviceSampleCount(2727);
    s.ack_duration = DeviceSampleCount(7490);
    s.answer_expiry = DeviceSampleCount(400000);
    return s;
}

// a data burst of OE3AAA-A (SSID code 16) to `dest` with 3 codewords (1200 user bytes), all decoded, the ACK flag set
AckCandidate burst(AddressHash dest) {
    AckCandidate c{};
    c.header = header_defaults();
    set_field(c.header.source, "OE3AAA");
    c.header.src_ssid = SsidCode(16);
    c.header.dest = dest;
    c.header.seq = 42;
    c.header.mode = 6;
    c.header.length = static_cast<uint16_t>(assert_ok("payload_length(1200)", payload_length(1200)));
    c.header.crc_ok = true;
    c.payload_demodulated = true;
    c.cw_ok = 0x7;
    c.codeword0_head[0] = 0x80;
    c.codeword0_head[1] = 0x00;
    c.sinr_payload_db = 21.3;
    c.sinr_pilot_db = 20.0;
    c.sinr_header_db = 18.0;
    c.burst_end = DeviceSample(1000000);
    return c;
}

}  // namespace

static TestSuite ack_decision_suite("AckDecision", [](Tester& it) {
    it("every status has its own name and exactly the ANSWER values succeed", [] {
        const AckStatus all[] = {AckStatus::ANSWER_HEADER_ONLY, AckStatus::ANSWER_REPEAT, AckStatus::ANSWER_FLAG, AckStatus::ANSWER_CODEWORD0_LOST,
                                 AckStatus::NO_ACKS_DISABLED, AckStatus::NO_HEADER, AckStatus::NO_NOT_DATA, AckStatus::NO_SSID_INVALID,
                                 AckStatus::NO_SOURCE_NOT_ASCII, AckStatus::NO_PAYLOAD_INVALID, AckStatus::NO_PAYLOAD_OVER_CAPACITY,
                                 AckStatus::NO_BROADCAST, AckStatus::NO_NOT_ADDRESSED, AckStatus::NO_HEADER_ONLY_REFUSED, AckStatus::NO_FLAG_CLEAR,
                                 AckStatus::NO_SINGLE_CODEWORD_LOST};
        for (AckStatus s : all) {
            const std::string name = status_name(s);
            expect_equals("success is the ANSWER_ prefix of " + name, name.rfind("ANSWER_", 0) == 0, status_succeeded(s));
            for (AckStatus o : all)
                if (o != s)
                    expect_true("names differ: " + name, name != status_name(o));
        }
        expect_equals("status_name(VALID)", std::string("VALID"), std::string(status_name(SourceAddressStatus::VALID)));
        expect_true("NOT_ASCII does not succeed", !status_succeeded(SourceAddressStatus::NOT_ASCII));
        expect_true("SSID_OUT_OF_RANGE does not succeed", !status_succeeded(SourceAddressStatus::SSID_OUT_OF_RANGE));
    });
    it("the source address is the hash of the full source call: base, '-' and the SSID text", [] {
        Header h = header_defaults();
        set_field(h.source, "oe3aaa");
        const struct {
            uint8_t code;
            const char* call;
        } cases[] = {{0, "OE3AAA"}, {1, "OE3AAA-1"}, {9, "OE3AAA-9"}, {10, "OE3AAA-10"}, {15, "OE3AAA-15"}, {16, "OE3AAA-A"}, {41, "OE3AAA-Z"}};
        for (const auto& c : cases) {
            h.src_ssid = SsidCode(c.code);
            const SourceAddress a = source_address(h);
            expect_true(std::string("valid: ") + c.call, a.succeeded());
            expect_equals(std::string("hash of ") + c.call, hash_of(c.call), a.hash);
        }
        h.src_ssid = SsidCode(42);
        expect_true("code 42 is SSID_OUT_OF_RANGE", source_address(h).status == SourceAddressStatus::SSID_OUT_OF_RANGE);
        h.src_ssid = SsidCode(0);
        h.source.bytes[2] = 0xC3;
        expect_true("a byte above 0x7F is NOT_ASCII", source_address(h).status == SourceAddressStatus::NOT_ASCII);
        set_field(h.source, "");
        h.src_ssid = SsidCode(1);
        expect_equals("an empty field with SSID 1 hashes '-1' (as Python format_call)", hash_of("-1"), source_address(h).hash);
    });
    it("rules 1 to 3 refuse in their order: disabled, header, type, SSID, broadcast, not addressed", [] {
        Settings s = station();
        AnswerTable t = assert_ok("table", AnswerTable::create(8));
        AckCandidate c = burst(hash_of("OE3BBB-1"));
        s.acks_enabled = false;
        c.header.crc_ok = false;
        expect_true("rule 1 before rule 2", decide_ack(c, t, s).status == AckStatus::NO_ACKS_DISABLED);
        s.acks_enabled = true;
        c.header.type = TYPE_ACK;
        expect_true("a failed CRC before the type", decide_ack(c, t, s).status == AckStatus::NO_HEADER);
        c.header.crc_ok = true;
        c.header.src_ssid = SsidCode(50);
        expect_true("type before the SSID", decide_ack(c, t, s).status == AckStatus::NO_NOT_DATA);
        c.header.type = TYPE_DATA;
        c.header.dest = AddressHash(BROADCAST);
        expect_true("SSID before the address", decide_ack(c, t, s).status == AckStatus::NO_SSID_INVALID);
        c.header.src_ssid = SsidCode(16);
        expect_true("a broadcast is never answered", decide_ack(c, t, s).status == AckStatus::NO_BROADCAST);
        c.header.dest = hash_of("OE3BBB-2");
        expect_true("another SSID of our base is not us", decide_ack(c, t, s).status == AckStatus::NO_NOT_ADDRESSED);
        expect_equals("nothing entered the table", 0, t.live(c.burst_end, s.answer_expiry));
    });
    it("an answered burst enters the table and its repeat without codeword 0 is answered; after the expiry it is not", [] {
        Settings s = station();
        AnswerTable t = assert_ok("table", AnswerTable::create(8));
        AckCandidate c = burst(hash_of("OE3BBB-1"));
        const AckDecision first = decide_ack(c, t, s);
        expect_true("first transmission: flag", first.status == AckStatus::ANSWER_FLAG);
        expect_equals("addressed: the aux call", 1, first.local_call);
        expect_equals("ACK destination: OE3AAA-A", hash_of("OE3AAA-A"), first.ack_dest);
        AckCandidate repeat = c;   // one codeword (codeword 1 again, no flag), lost again
        repeat.header.length = static_cast<uint16_t>(assert_ok("payload_length(400)", payload_length(400)));
        repeat.cw_ok = 0;
        repeat.codeword0_head[0] = 0;
        repeat.burst_end = c.burst_end + DeviceSampleCount(50000);
        expect_true("the repeat is answered by rule 5", decide_ack(repeat, t, s).status == AckStatus::ANSWER_REPEAT);
        repeat.burst_end = c.burst_end + DeviceSampleCount(50000) + s.answer_expiry + DeviceSampleCount(1);   // the rule-5 answer moved the entry's time to the repeat
        expect_true("after the expiry the single lost codeword is not answered", decide_ack(repeat, t, s).status == AckStatus::NO_SINGLE_CODEWORD_LOST);
        repeat.header.seq = 43;
        repeat.burst_end = c.burst_end + DeviceSampleCount(60000);
        expect_true("another sequence is not a repeat", decide_ack(repeat, t, s).status == AckStatus::NO_SINGLE_CODEWORD_LOST);
    });
    it("header-only data bursts follow the setting alone (rule 4 decides before the table)", [] {
        Settings s = station();
        AnswerTable t = assert_ok("table", AnswerTable::create(8));
        AckCandidate c = burst(hash_of("OE3BBB"));
        c.header.mode = NO_PAYLOAD;
        c.header.length = 0;
        expect_true("answered", decide_ack(c, t, s).status == AckStatus::ANSWER_HEADER_ONLY);
        s.answer_header_only = false;
        expect_true("refused although the same burst is in the table now", decide_ack(c, t, s).status == AckStatus::NO_HEADER_ONLY_REFUSED);
    });
    it("rule 6 reads ACK_FLAG from codeword 0, and a codeword 0 of one user byte never asks", [] {
        Settings s = station();
        AnswerTable t = assert_ok("table", AnswerTable::create(8));
        AckCandidate c = burst(hash_of("OE3BBB"));
        c.codeword0_head[0] = 0x7F;
        c.codeword0_head[1] = 0xFF;
        expect_true("every bit but bit 15", decide_ack(c, t, s).status == AckStatus::NO_FLAG_CLEAR);
        c.header.length = static_cast<uint16_t>(assert_ok("payload_length(1)", payload_length(1)));
        c.codeword0_head[0] = 0x80;
        c.cw_ok = 1;
        expect_true("one user byte", decide_ack(c, t, s).status == AckStatus::NO_FLAG_CLEAR);
        c.header.length = static_cast<uint16_t>(assert_ok("payload_length(2)", payload_length(2)));
        expect_true("two user bytes with the flag", decide_ack(c, t, s).status == AckStatus::ANSWER_FLAG);
    });
    it("payloads the frame cannot carry are refused under rule 2", [] {
        Settings s = station();
        AnswerTable t = assert_ok("table", AnswerTable::create(8));
        AckCandidate c = burst(hash_of("OE3BBB"));
        c.header.mode = 12;
        expect_true("mode 12", decide_ack(c, t, s).status == AckStatus::NO_PAYLOAD_INVALID);
        c.header.mode = 6;
        c.header.length = CRC_BYTES;
        expect_true("length 4", decide_ack(c, t, s).status == AckStatus::NO_PAYLOAD_INVALID);
        c.header.length = MAX_CODEWORDS * MAX_CW_BYTES + 1;
        expect_true("17 codewords", decide_ack(c, t, s).status == AckStatus::NO_PAYLOAD_OVER_CAPACITY);
        c.header.length = MAX_CODEWORDS * MAX_CW_BYTES;
        expect_true("16 codewords", decide_ack(c, t, s).status == AckStatus::ANSWER_FLAG);
    });
    it("the ACK header carries the addressed call, the bitmap of this burst and the SINR report", [] {
        Settings s = station();
        AnswerTable t = assert_ok("table", AnswerTable::create(8));
        AckCandidate c = burst(hash_of("OE3BBB-1"));
        c.cw_ok = 0xFFFD;   // bits above the 3 codewords are not reported
        const AckDecision d = decide_ack(c, t, s);
        assert_true("answered", d.succeeded());
        Header a = ack_header(c, d, s);
        expect_equals("type", TYPE_ACK, a.type);
        expect_equals("source SSID", SsidCode(1), a.src_ssid);
        expect_true("source base", memcmp(a.source.bytes, "OE3BBB  ", CALLSIGN_FIELD_LEN) == 0);
        expect_equals("dest", hash_of("OE3AAA-A"), a.dest);
        expect_equals("seq", 42, a.seq);
        expect_equals("bitmap of 3 codewords", 0x5, a.ack);
        expect_equals("payload SINR", sinr_code(21.3), a.sinr);
        expect_equals("no payload in an ACK", NO_PAYLOAD, a.mode);
        c.sinr_payload_db = NAN;
        expect_equals("pilot SINR when the payload SINR is missing", sinr_code(20.0), ack_header(c, d, s).sinr);
        c.payload_demodulated = false;
        a = ack_header(c, d, s);
        expect_equals("payload not demodulated: bitmap 0", 0, a.ack);
        expect_equals("payload not demodulated: no report", 255, a.sinr);
    });
    it("settings with no local call abort in decide_ack (the binding checks them first)", [] {
        Settings s = station();
        s.n_local_calls = 0;
        AnswerTable t = assert_ok("table", AnswerTable::create(8));
        const AckCandidate c = burst(hash_of("OE3BBB"));
        assert_aborts("n_local_calls 0", "decide_ack: n_local_calls outside 1 .. MAX_LOCAL_CALLS", [&] { (void)decide_ack(c, t, s); });
    });
    it("an ACK header for a decision that does not answer is a call-order error", [] {
        const Settings s = station();
        const AckCandidate c = burst(hash_of("OE3BBB"));
        AckDecision d;
        d.status = AckStatus::NO_FLAG_CLEAR;
        d.local_call = 0;
        d.ack_dest = AddressHash();
        assert_aborts("ack_header of NO_FLAG_CLEAR", "ack_header: the decision does not answer", [&] { (void)ack_header(c, d, s); });
    }).tag("debug");
    it("an ACK header with a local call index outside the settings aborts", [] {
        const Settings s = station();
        const AckCandidate c = burst(hash_of("OE3BBB"));
        AckDecision d;
        d.status = AckStatus::ANSWER_FLAG;
        d.local_call = 2;
        d.ack_dest = AddressHash();
        assert_aborts("local call 2 of 2", "ack_header: local call index out of range", [&] { (void)ack_header(c, d, s); });
    });
});
