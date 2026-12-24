// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The sender's side of the exchange against hand values; the action-by-action equivalence with tnc/radio_ack.py run_exchange is in the vector file
// (tests/exchange_sender_vectors.cpp, kind "exchange_sender").
#include "exchange/exchange_sender.h"

#include <cstring>
#include <string>

#include "base/error_or.h"
#include "base/span.h"
#include "exchange/ack_timing.h"
#include "exchange/settings.h"
#include "frame/header.h"
#include "test_framework.h"
#include "modem_adapters.h"

using namespace modem;
using namespace test_framework;

namespace {

// pi4_hat150-like values at 192 kS/s: TA 2727 (half 1364), ACK 7490, m 10 ms, k 1
Settings product_like() {
    Settings s{};
    s.acks_enabled = true;
    s.answer_header_only = true;
    s.n_local_calls = 1;
    memcpy(s.local_calls[0].base.bytes, "OE3AAA  ", CALLSIGN_FIELD_LEN);
    s.local_calls[0].address_hash = AddressHash(0x1000);
    s.turnaround = DeviceSampleCount(2727);
    s.ack_duration = DeviceSampleCount(7490);
    s.decode.c0 = 2737.5f;
    s.decode.c1_per_bit = 0.0257f;
    s.decode.c2_per_symbol[0] = 0.758f;
    s.decode.c2_per_symbol[1] = 0.837f;
    s.decode.c2_per_symbol[2] = 1.065f;
    s.decode.k = 1.0f;
    s.decode.margin = DeviceSampleCount(1920);
    s.answer_expiry = DeviceSampleCount(192000);
    return s;
}

const AddressHash SENDER(0x1000);
const AddressHash PEER(0x2000);

// a data job of four codewords of 300 user bytes (1200 user bytes, mode 9, 28.3 ksym/s)
ExchangeJob data_job() {
    ExchangeJob j{};
    j.seq = 77;
    j.sender = SENDER;
    j.peer = PEER;
    j.mode = 9;
    j.rate = 0;
    j.ack_requested = true;
    j.retry_max = 3;
    j.n_codewords = 4;
    for (int32_t c = 0; c < 4; c++)
        j.codeword_bytes[c] = 300 + c;
    return j;
}

ExchangeJob probe_job() {
    ExchangeJob j{};
    j.seq = 5;
    j.sender = SENDER;
    j.peer = PEER;
    j.probe = true;
    j.retry_max = 2;
    return j;
}

// the ACK of the exchange: source = the hash of the peer's call, so a header whose source field hashes to PEER is needed: the hash is a CRC of the
// text, so the test uses the real one
Header ack_from(const char* call, AddressHash dest, uint16_t seq, uint16_t bitmap, uint8_t sinr = 120) {
    Header h = header_defaults();
    h.type = TYPE_ACK;
    for (int32_t i = 0; i < CALLSIGN_FIELD_LEN; i++)
        h.source.bytes[i] = i < static_cast<int32_t>(strlen(call)) ? static_cast<uint8_t>(call[i]) : static_cast<uint8_t>(' ');
    h.dest = dest;
    h.seq = seq;
    h.ack = bitmap;
    h.sinr = sinr;
    return h;
}

AddressHash hash_of(const char* call) { return assert_ok("callsign_hash", callsign_hash(Span<const uint8_t>(reinterpret_cast<const uint8_t*>(call), strlen(call)))); }

// the job's peer is the hash of the ACK's call
ExchangeJob with_peer(ExchangeJob j, const char* call) {
    j.peer = hash_of(call);
    return j;
}

DeviceSample at(int64_t t) { return DeviceSample(t); }

}  // namespace

static TestSuite exchange_sender_suite("ExchangeSender", [](Tester& it) {
    it("the status names and the two successes", [] {
        expect_equals("ACKED", std::string("ACKED"), std::string(status_name(ExchangeStatus::ACKED)));
        expect_equals("UNREACHABLE_ACK_LATE", std::string("UNREACHABLE_ACK_LATE"), std::string(status_name(ExchangeStatus::UNREACHABLE_ACK_LATE)));
        expect_true("ACKED succeeded", status_succeeded(ExchangeStatus::ACKED));
        expect_true("SENT succeeded", status_succeeded(ExchangeStatus::SENT));
        for (ExchangeStatus s : {ExchangeStatus::GAVE_UP_MISSING, ExchangeStatus::GAVE_UP_NO_ACK, ExchangeStatus::GAVE_UP_ACK_LATE,
                                 ExchangeStatus::UNREACHABLE_NO_ACK, ExchangeStatus::UNREACHABLE_ACK_LATE, ExchangeStatus::CANCELLED})
            expect_true(std::string(status_name(s)) + " did not succeed", !status_succeeded(s));
    });
    it("a job is checked: codeword count, probe against data, sizes, total length, mode and rate, retry limit, broadcast", [] {
        expect_no_error("a data job", check_exchange_job(data_job()));
        expect_no_error("a probe", check_exchange_job(probe_job()));
        ExchangeJob j = data_job();
        j.n_codewords = 0;
        expect_error("a data burst without codewords", ErrorCode::SIZE_OUT_OF_RANGE, check_exchange_job(j));
        j = probe_job();
        j.n_codewords = 1;
        j.codeword_bytes[0] = 10;
        expect_error("a probe with a codeword", ErrorCode::SIZE_OUT_OF_RANGE, check_exchange_job(j));
        j = data_job();
        j.n_codewords = MAX_CODEWORDS + 1;
        expect_error("17 codewords", ErrorCode::SIZE_OUT_OF_RANGE, check_exchange_job(j));
        j = data_job();
        j.n_codewords = MAX_CODEWORDS;
        for (int32_t c = 0; c < MAX_CODEWORDS; c++)
            j.codeword_bytes[c] = 497;
        expect_error("16 x 497 user bytes (above 7936)", ErrorCode::SIZE_OUT_OF_RANGE, check_exchange_job(j));
        j.codeword_bytes[0] = 0;
        expect_error("a codeword of 0 bytes", ErrorCode::ARGUMENT_OUT_OF_RANGE, check_exchange_job(j));
        j = data_job();
        j.mode = N_MODES;
        expect_error("mode 11", ErrorCode::ARGUMENT_OUT_OF_RANGE, check_exchange_job(j));
        j = data_job();
        j.rate = 3;
        expect_error("rate 3", ErrorCode::ARGUMENT_OUT_OF_RANGE, check_exchange_job(j));
        j = data_job();
        j.retry_max = -1;
        expect_error("a negative retry limit", ErrorCode::ARGUMENT_OUT_OF_RANGE, check_exchange_job(j));
        j = data_job();
        j.peer = AddressHash(BROADCAST);
        expect_error("an ACK from the broadcast address", ErrorCode::ARGUMENT_OUT_OF_RANGE, check_exchange_job(j));
        j.ack_requested = false;
        expect_no_error("a broadcast burst without an ACK request", check_exchange_job(j));
        ExchangeSender sender;
        j = data_job();
        j.n_codewords = 0;
        expect_error("start refuses a bad job", ErrorCode::SIZE_OUT_OF_RANGE, sender.start(j, at(0), product_like()));
        expect_true("and stays idle", !sender.active());
        Settings s = product_like();
        s.n_local_calls = 0;
        expect_error("start refuses bad settings", ErrorCode::SIZE_OUT_OF_RANGE, sender.start(data_job(), at(0), s));
    });
    it("the first transmission is all codewords at the earliest start, with the user bytes and the header length of the burst", [] {
        ExchangeSender sender;
        const ExchangeAction a = assert_ok("start", sender.start(data_job(), at(5000), product_like()));
        expect_true("a new TRANSMIT", a.step == ExchangeStep::TRANSMIT && a.is_new);
        expect_equals("at", int64_t{5000}, a.at.index());
        expect_equals("all four codewords", 0xF, static_cast<int32_t>(a.codeword_mask));
        expect_equals("n_codewords", 4, a.n_codewords);
        expect_equals("user bytes = the sum of the codeword sizes", 300 + 301 + 302 + 303, a.n_user_bytes);
        expect_equals("header length = 1206 user bytes in 3 codewords + 3 x 4 CRC bytes", 1206 + 12, a.header_length);
        expect_true("active", sender.active());
    });
    it("a burst without an ACK request ends at the burst end: SENT, the channel free TA / 2 later", [] {
        ExchangeSender sender;
        ExchangeJob j = data_job();
        j.ack_requested = false;
        (void)assert_ok("start", sender.start(j, at(0), product_like()));
        const ExchangeAction a = sender.on_transmitted(at(100000));
        expect_true("DONE", a.step == ExchangeStep::DONE && a.is_new);
        expect_equals("SENT", std::string("SENT"), std::string(status_name(a.status)));
        expect_equals("free at burst end + ceil(TA / 2)", int64_t{100000 + 1364}, a.at.index());
        expect_equals("one transmission", 1, sender.outcome().transmissions);
        expect_equals("nothing confirmed", 0, static_cast<int32_t>(sender.outcome().confirmed_mask));
        expect_true("idle again", !sender.active());
    });
    it("the ACK slot of a probe is TA + ACK + m (no decode term); a probe is always acknowledged and has no payload", [] {
        ExchangeSender sender;
        const ExchangeAction t = assert_ok("start", sender.start(with_peer(probe_job(), "OE3BBB"), at(0), product_like()));
        expect_equals("no codewords", 0, t.n_codewords);
        expect_equals("no user bytes", 0, t.n_user_bytes);
        expect_equals("no header length", 0, t.header_length);
        const ExchangeAction w = sender.on_transmitted(at(10000));
        expect_true("WAIT_ACK although ack_requested is false", w.step == ExchangeStep::WAIT_ACK);
        expect_equals("deadline", int64_t{10000 + 2727 + 7490 + 1920}, w.at.index());
    });
    it("the ACK slot of a data burst is the late bound of its header; a repeat uses the header of the repeat", [] {
        const Settings s = product_like();
        ExchangeSender sender;
        const ExchangeJob j = with_peer(data_job(), "OE3BBB");
        (void)assert_ok("start", sender.start(j, at(0), s));
        Header h = header_defaults();
        h.mode = 9;
        h.rate = 0;
        h.length = 1206 + 12;
        ExchangeAction w = sender.on_transmitted(at(50000));
        expect_equals("full burst", 50000 + late_ack_bound(h, s).count(), w.at.index());
        const Header ack = ack_from("OE3BBB", SENDER, 77, 0b0101);   // codewords 0 and 2 of the burst received
        const ExchangeAction r = sender.on_ack(ack, at(55000));
        expect_true("a repeat of codewords 1 and 3", r.step == ExchangeStep::TRANSMIT && r.codeword_mask == 0b1010);
        expect_equals("start at the ACK end + ceil(TA / 2)", int64_t{55000 + 1364}, r.at.index());
        expect_equals("user bytes of the repeat", 301 + 303, r.n_user_bytes);
        expect_equals("header length of the repeat", 604 + 4 * 2, r.header_length);
        w = sender.on_transmitted(at(70000));
        h.length = static_cast<uint16_t>(r.header_length);
        expect_equals("repeat", 70000 + late_ack_bound(h, s).count(), w.at.index());
    });
    it("the bitmap bit j confirms the j-th codeword of the last transmission, bits beyond it are ignored, the report is kept", [] {
        ExchangeSender sender;
        (void)assert_ok("start", sender.start(with_peer(data_job(), "OE3BBB"), at(0), product_like()));
        (void)sender.on_transmitted(at(1000));
        ExchangeAction r = sender.on_ack(ack_from("OE3BBB", SENDER, 77, 0b0110, 131), at(2000));   // codewords 1 and 2 ok
        expect_equals("0 and 3 again", 0b1001, static_cast<int32_t>(r.codeword_mask));
        (void)sender.on_transmitted(at(30000));
        r = sender.on_ack(ack_from("OE3BBB", SENDER, 77, 0b1110, 132), at(31000));   // j = 1 (codeword 3) ok, j = 0 failed; high bits are not codewords
        expect_equals("0 again", 0b0001, static_cast<int32_t>(r.codeword_mask));
        (void)sender.on_transmitted(at(60000));
        r = sender.on_ack(ack_from("OE3BBB", SENDER, 77, 0xFFFF, 133), at(61000));
        expect_true("ACKED", r.step == ExchangeStep::DONE && r.status == ExchangeStatus::ACKED);
        expect_equals("free at ACK end + TA / 2", int64_t{61000 + 1364}, r.at.index());
        const ExchangeOutcome o = sender.outcome();
        expect_equals("three transmissions", 3, o.transmissions);
        expect_equals("all confirmed", 0xF, static_cast<int32_t>(o.confirmed_mask));
        expect_equals("the last report", 133, static_cast<int32_t>(o.sinr_code));
    });
    it("an ACK that is not for the exchange is ignored and counted: wrong sequence, source, destination, type, CRC, or nothing waiting", [] {
        ExchangeSender sender;
        const ExchangeJob j = with_peer(data_job(), "OE3BBB");
        (void)assert_ok("start", sender.start(j, at(0), product_like()));
        ExchangeAction r = sender.on_ack(ack_from("OE3BBB", SENDER, 77, 0xF), at(10));
        expect_true("no transmission has ended yet: ignored", !r.is_new && r.step == ExchangeStep::TRANSMIT);
        const ExchangeAction w = sender.on_transmitted(at(1000));
        const Header good = ack_from("OE3BBB", SENDER, 77, 0xF);
        Header bad = good;
        bad.seq = 78;
        expect_true("another sequence", !sender.on_ack(bad, at(2000)).is_new);
        bad = ack_from("OE3CCC", SENDER, 77, 0xF);
        expect_true("another source", !sender.on_ack(bad, at(2000)).is_new);
        bad = ack_from("OE3BBB", AddressHash(0x1001), 77, 0xF);
        expect_true("another destination", !sender.on_ack(bad, at(2000)).is_new);
        bad = good;
        bad.type = TYPE_DATA;
        expect_true("a data header", !sender.on_ack(bad, at(2000)).is_new);
        bad = good;
        bad.crc_ok = false;
        expect_true("a header with a wrong CRC", !sender.on_ack(bad, at(2000)).is_new);
        bad = good;
        bad.src_ssid = SsidCode(MAX_SSID_CODE + 1);
        expect_true("an invalid SSID", !sender.on_ack(bad, at(2000)).is_new);
        expect_equals("seven ignored", int64_t{7}, sender.ignored_acks());
        const ExchangeAction still = sender.on_ack(bad, at(2000));
        expect_true("the waiting action is unchanged", still.step == ExchangeStep::WAIT_ACK && still.at == w.at);
        r = sender.on_ack(good, at(2000));
        expect_true("the real ACK completes it", r.step == ExchangeStep::DONE && r.status == ExchangeStatus::ACKED);
        r = sender.on_ack(good, at(2100));
        expect_true("a duplicate after DONE is ignored", !r.is_new && r.step == ExchangeStep::DONE);
        expect_equals("outcome unchanged", 1, sender.outcome().transmissions);
    });
    it("the source is compared as the hash of the full call, so an SSID matters", [] {
        ExchangeSender sender;
        (void)assert_ok("start", sender.start(with_peer(data_job(), "OE3BBB-1"), at(0), product_like()));
        (void)sender.on_transmitted(at(1000));
        Header h = ack_from("OE3BBB", SENDER, 77, 0xF);
        h.src_ssid = SsidCode(2);
        expect_true("OE3BBB-2 is not OE3BBB-1", !sender.on_ack(h, at(2000)).is_new);
        h.src_ssid = SsidCode(1);
        expect_true("OE3BBB-1 is", sender.on_ack(h, at(2000)).step == ExchangeStep::DONE);
    });
    it("an ACK ending at the bound is in time; one sample later it is late; the late ACK takes the time-out path (repeat at the bound) and is counted", [] {
        const Settings s = product_like();
        ExchangeSender sender;
        (void)assert_ok("start", sender.start(with_peer(data_job(), "OE3BBB"), at(0), s));
        const int64_t deadline = sender.on_transmitted(at(1000)).at.index();
        const Header ack = ack_from("OE3BBB", SENDER, 77, 0xF);
        ExchangeAction r = sender.on_ack(ack, at(deadline + 1));
        expect_true("late: a repeat of everything", r.step == ExchangeStep::TRANSMIT && r.codeword_mask == 0xF);
        expect_equals("at the bound", deadline, r.at.index());
        expect_equals("one late ACK", 1, sender.outcome().late_acks);
        expect_equals("the late ACK's report is not used", 255, static_cast<int32_t>(sender.outcome().sinr_code));
        const int64_t deadline2 = sender.on_transmitted(at(40000)).at.index();
        r = sender.on_ack(ack, at(deadline2));
        expect_true("ending exactly at the bound is in time", r.step == ExchangeStep::DONE && r.status == ExchangeStatus::ACKED);
    });
    it("the time-out needs the frontier past the bound: at the bound nothing happens, one sample later the same codewords are sent again at the bound", [] {
        ExchangeSender sender;
        (void)assert_ok("start", sender.start(with_peer(data_job(), "OE3BBB"), at(0), product_like()));
        const int64_t deadline = sender.on_transmitted(at(1000)).at.index();
        ExchangeAction r = sender.on_frontier(at(deadline - 5));
        expect_true("inside the slot", !r.is_new && r.step == ExchangeStep::WAIT_ACK);
        r = sender.on_frontier(at(deadline));
        expect_true("at the bound", !r.is_new && r.step == ExchangeStep::WAIT_ACK);
        r = sender.on_frontier(at(deadline + 1));
        expect_true("past the bound: the same codewords again", r.is_new && r.step == ExchangeStep::TRANSMIT && r.codeword_mask == 0xF);
        expect_equals("repeat start", deadline, r.at.index());
        r = sender.on_frontier(at(deadline + 100000));
        expect_true("a transmission is due: the frontier changes nothing", !r.is_new && r.step == ExchangeStep::TRANSMIT);
    });
    it("order of events: the frontier before a queued ACK times the exchange out and the ACK is then ignored; the ACK first sees it as late", [] {
        const Header ack = ack_from("OE3BBB", SENDER, 77, 0xF);
        ExchangeSender wrong;
        (void)assert_ok("start", wrong.start(with_peer(data_job(), "OE3BBB"), at(0), product_like()));
        const int64_t deadline = wrong.on_transmitted(at(1000)).at.index();
        (void)wrong.on_frontier(at(deadline + 1));
        const ExchangeAction r = wrong.on_ack(ack, at(deadline + 500));
        expect_true("the ACK finds a transmission due: ignored", !r.is_new && r.step == ExchangeStep::TRANSMIT);
        expect_equals("counted as ignored", int64_t{1}, wrong.ignored_acks());
        expect_equals("no late ACK recorded", 0, wrong.outcome().late_acks);
        ExchangeSender right;
        (void)assert_ok("start", right.start(with_peer(data_job(), "OE3BBB"), at(0), product_like()));
        (void)right.on_transmitted(at(1000));
        const ExchangeAction q = right.on_ack(ack, at(deadline + 500));
        expect_true("the ACK first: the repeat at the same time", q.is_new && q.step == ExchangeStep::TRANSMIT && q.at.index() == deadline);
        expect_equals("the late ACK is recorded", 1, right.outcome().late_acks);
        expect_equals("nothing ignored", int64_t{0}, right.ignored_acks());
    });
    it("retries to the limit: retry_max + 1 transmissions, then GAVE_UP_NO_ACK; with retry_max 0 the first time-out ends it", [] {
        for (int32_t retry_max : {0, 1, 3}) {
            ExchangeSender sender;
            ExchangeJob j = with_peer(data_job(), "OE3BBB");
            j.retry_max = retry_max;
            ExchangeAction a = assert_ok("start", sender.start(j, at(0), product_like()));
            int32_t n = 0;
            while (a.step == ExchangeStep::TRANSMIT) {
                n++;
                const ExchangeAction w = sender.on_transmitted(a.at + DeviceSampleCount(20000));
                a = sender.on_frontier(w.at + DeviceSampleCount(1));
            }
            expect_equals("transmissions", retry_max + 1, n);
            expect_equals("status", std::string("GAVE_UP_NO_ACK"), std::string(status_name(a.status)));
            expect_equals("outcome transmissions", retry_max + 1, sender.outcome().transmissions);
            expect_equals("nothing confirmed", 0, static_cast<int32_t>(sender.outcome().confirmed_mask));
        }
    });
    it("every cause of giving up has its own status: missing codewords, a lost ACK, a late ACK; a probe: unreachable", [] {
        ExchangeJob j = with_peer(data_job(), "OE3BBB");
        j.retry_max = 0;
        ExchangeSender sender;
        (void)assert_ok("start", sender.start(j, at(0), product_like()));
        (void)sender.on_transmitted(at(1000));
        ExchangeAction a = sender.on_ack(ack_from("OE3BBB", SENDER, 77, 0b0011), at(2000));
        expect_equals("missing", std::string("GAVE_UP_MISSING"), std::string(status_name(a.status)));
        expect_equals("two confirmed", 0b0011, static_cast<int32_t>(sender.outcome().confirmed_mask));
        expect_equals("free at ACK end + TA / 2", int64_t{2000 + 1364}, a.at.index());
        (void)assert_ok("start 2", sender.start(j, at(0), product_like()));
        const int64_t deadline = sender.on_transmitted(at(1000)).at.index();
        a = sender.on_ack(ack_from("OE3BBB", SENDER, 77, 0xF), at(deadline + 5));
        expect_equals("late", std::string("GAVE_UP_ACK_LATE"), std::string(status_name(a.status)));
        expect_equals("free at the bound", deadline, a.at.index());
        ExchangeJob p = with_peer(probe_job(), "OE3BBB");
        p.retry_max = 0;
        (void)assert_ok("start 3", sender.start(p, at(0), product_like()));
        const int64_t pd = sender.on_transmitted(at(1000)).at.index();
        a = sender.on_frontier(at(pd + 1));
        expect_equals("probe unanswered", std::string("UNREACHABLE_NO_ACK"), std::string(status_name(a.status)));
        (void)assert_ok("start 4", sender.start(p, at(0), product_like()));
        const int64_t pd2 = sender.on_transmitted(at(1000)).at.index();
        a = sender.on_ack(ack_from("OE3BBB", SENDER, 5, 0), at(pd2 + 5));
        expect_equals("probe answered too late (a stream-time case; Python's probe path has no late rule)", std::string("UNREACHABLE_ACK_LATE"),
                      std::string(status_name(a.status)));
    });
    it("a probe's answer ends the exchange; the probe slack is added to the repeat and to the end on both paths", [] {
        ExchangeSender sender;
        ExchangeJob p = with_peer(probe_job(), "OE3BBB");
        p.probe_slack = DeviceSampleCount(1920);
        (void)assert_ok("start", sender.start(p, at(0), product_like()));
        const int64_t d1 = sender.on_transmitted(at(1000)).at.index();
        ExchangeAction a = sender.on_frontier(at(d1 + 1));
        expect_true("a repeat after the time-out plus the slack", a.step == ExchangeStep::TRANSMIT && a.at.index() == d1 + 1920);
        (void)sender.on_transmitted(at(20000));
        a = sender.on_ack(ack_from("OE3BBB", SENDER, 5, 0, 99), at(22000));
        expect_true("answered", a.step == ExchangeStep::DONE && a.status == ExchangeStatus::ACKED);
        expect_equals("free at ACK end + TA / 2 + slack", int64_t{22000 + 1364 + 1920}, a.at.index());
        expect_equals("the header SINR report", 99, static_cast<int32_t>(sender.outcome().sinr_code));
        ExchangeJob d = with_peer(data_job(), "OE3BBB");
        d.probe_slack = DeviceSampleCount(1920);
        (void)assert_ok("start data", sender.start(d, at(0), product_like()));
        const int64_t dd = sender.on_transmitted(at(1000)).at.index();
        a = sender.on_frontier(at(dd + 1));
        expect_equals("a data burst ignores the slack", dd, a.at.index());
    });
    it("the settings are a snapshot at start: a later change of the caller's copy does not move the exchange", [] {
        Settings s = product_like();
        ExchangeSender sender;
        (void)assert_ok("start", sender.start(with_peer(probe_job(), "OE3BBB"), at(0), s));
        s.turnaround = DeviceSampleCount(99999);
        s.decode.margin = DeviceSampleCount(99999);
        expect_equals("deadline of the snapshot", int64_t{1000 + 2727 + 7490 + 1920}, sender.on_transmitted(at(1000)).at.index());
    });
    it("cancel ends an active exchange with CANCELLED; idle or done: nothing", [] {
        ExchangeSender sender;
        expect_true("idle cancel changes nothing", !sender.cancel(at(5)).is_new);
        (void)assert_ok("start", sender.start(with_peer(data_job(), "OE3BBB"), at(0), product_like()));
        ExchangeAction a = sender.cancel(at(123));
        expect_true("DONE", a.is_new && a.step == ExchangeStep::DONE && a.status == ExchangeStatus::CANCELLED);
        expect_equals("free at now", int64_t{123}, a.at.index());
        expect_true("a second cancel changes nothing", !sender.cancel(at(200)).is_new);
        (void)assert_ok("restart after DONE", sender.start(probe_job(), at(0), product_like()));
    });
#ifdef MODULE_DEBUG
    it("call order: start while active, on_transmitted without a transmission due", [] {
        ExchangeSender sender;
        assert_aborts("on_transmitted when idle", "ExchangeSender::on_transmitted without a transmission due", [&] { (void)sender.on_transmitted(at(0)); });
        (void)assert_ok("start", sender.start(with_peer(data_job(), "OE3BBB"), at(0), product_like()));
        assert_aborts("start while active", "ExchangeSender::start while an exchange is active",
                      [&] { (void)sender.start(data_job(), at(0), product_like()); });
        (void)sender.on_transmitted(at(1000));
        assert_aborts("a second on_transmitted while waiting", "ExchangeSender::on_transmitted without a transmission due", [&] { (void)sender.on_transmitted(at(2000)); });
    });
#endif
});
