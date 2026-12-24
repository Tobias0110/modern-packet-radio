// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// BurstTransceiver step 2 end to end (task 0097 D.2 - D.4): two objects in step mode joined by a cable (each one's TX stream is the other's RX stream plus weak noise, and a
// weak leak of its own TX into its own RX). A submits an exchange job; B answers; A's TX path matches the ACK through the real RX chain and posts EXCHANGE_DONE:
//   * ACKED with every codeword confirmed, free at the ACK's end + TA / 2 (the end B reports in ACK_SENT);
//   * with B's ACKs off: the time-out, the repeat after the frontier passed the bound (the detection lag is measured and printed), GAVE_UP_NO_ACK;
//   * own-transmission marking: with it A does not hear its own burst through the leak; with it off A does (the layer hears itself, the check of part E.3);
//   * the front end of A: the driver is on only inside the window of each transmission.
#include <complex>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

#include "base/buffer.h"
#include "base/closed_types.h"
#include "exchange/ack_timing.h"
#include "exchange/exchange_sender.h"
#include "frame/header.h"
#include "frame/payload.h"
#include "modem_constants.h"
#include "rx_stage_stream.h"
#include "test_framework.h"
#include "transceiver/burst_transceiver.h"

using namespace modem;
using namespace test_framework;

namespace {

typedef std::complex<float> Cf;

constexpr int32_t RATE = 150000;
constexpr int64_t TA = 2727, ACK_SAMPLES = 7490;

AddressHash hash_of(const char* t) {
    return assert_ok(std::string("callsign_hash of ") + t, callsign_hash(Span<const uint8_t>(reinterpret_cast<const uint8_t*>(t), static_cast<ptrdiff_t>(strlen(t)))));
}

void set_field(Callsign& field, const char* base) {
    const size_t n = strlen(base);
    for (size_t i = 0; i < CALLSIGN_FIELD_LEN; i++)
        field.bytes[i] = i < n ? static_cast<uint8_t>(base[i]) : static_cast<uint8_t>(' ');
}

Settings station(const char* call, bool acks) {
    Settings s{};
    s.acks_enabled = acks;
    s.answer_header_only = true;
    s.n_local_calls = 1;
    set_field(s.local_calls[0].base, call);
    s.local_calls[0].address_hash = hash_of(call);
    s.turnaround = DeviceSampleCount(TA);
    s.ack_duration = DeviceSampleCount(ACK_SAMPLES);
    s.decode.margin = DeviceSampleCount(1920);
    s.answer_expiry = DeviceSampleCount(400000);
    return s;
}

TransceiverConfig config_of(bool mark, int64_t driver_lead, int64_t tail) {
    TransceiverConfig config;
    config.rx.device_rate = RATE;
    config.rx.v3b = false;
    config.rx.dc_fit = false;
    config.mark_own_tx = mark;
    config.driver_lead = DeviceSampleCount(driver_lead);
    config.tail = DeviceSampleCount(tail);
    config.front_end_log = 64;
    return config;
}

TxJob exchange_job(int64_t start, uint16_t seq, bool ack_requested, int32_t retry_max) {
    TxJob job{};
    job.header = header_defaults();
    job.header.type = TYPE_DATA;
    job.header.dest = hash_of("OE3BBB");
    job.header.seq = seq;
    assert_ok("source", header_set_source(job.header, Span<const uint8_t>(reinterpret_cast<const uint8_t*>("OE3TEC"), 6)));
    job.has_payload = true;
    job.mode = 6;
    job.rate = 0;
    job.n_user = 1200;
    for (int32_t i = 0; i < 1200; i++)
        job.user[i] = static_cast<uint8_t>((i * 37 + seq * 11 + 5) & 0xFF);
    job.user[0] = 0x80;   // the ACK flag of codeword 0
    job.user[1] = 0x00;
    job.start = DeviceSample(start);
    job.exchange = true;
    job.ex.sender = hash_of("OE3TEC");
    job.ex.ack_requested = ack_requested;
    job.ex.retry_max = retry_max;
    job.ex.n_codewords = 3;
    for (int32_t c = 0; c < 3; c++)
        job.ex.codeword_bytes[c] = 400;
    return job;
}

struct Seen {
    std::vector<Event> a, b;
};

void collect(BurstTransceiver& t, std::vector<Event>& out) {
    Buffer<Event> buf = assert_ok("event buffer", Buffer<Event>::create(512));
    const int32_t n = t.poll_events(buf.span());
    for (int32_t i = 0; i < n; i++) {
        out.push_back(buf[i]);
        t.release_result(buf[i]);
    }
}

// The cable: per block, A's TX goes to B's RX and B's TX to A's RX, each with noise; `leak` of a station's own TX also reaches its own RX. Runs until `until`
// returns true or `max_blocks` blocks have passed.
template <typename Done> Seen run_duplex(BurstTransceiver& a, BurstTransceiver& b, float leak, int64_t max_blocks, Done until) {
    const int32_t n = a.block();
    Buffer<Cf> ta = assert_ok("ta", Buffer<Cf>::create(n)), tb = assert_ok("tb", Buffer<Cf>::create(n));
    Buffer<Cf> xa = assert_ok("xa", Buffer<Cf>::create(n)), xb = assert_ok("xb", Buffer<Cf>::create(n));
    uint32_t seed_a = 17, seed_b = 29;
    Seen seen;
    for (int64_t k = 0; k < max_blocks; k++) {
        a.step_pull_tx(ta.span());
        b.step_pull_tx(tb.span());
        rx_stage_test::fill_noise(xa.data(), n, 0.01f, seed_a);
        rx_stage_test::fill_noise(xb.data(), n, 0.01f, seed_b);
        for (int32_t i = 0; i < n; i++) {
            xa[i] += tb[i] + leak * ta[i];
            xb[i] += ta[i] + leak * tb[i];
        }
        assert_no_error("A push", a.step_push_rx(xa.const_span()));
        assert_no_error("B push", b.step_push_rx(xb.const_span()));
        collect(a, seen.a);
        collect(b, seen.b);
        if (until(seen))
            break;
    }
    return seen;
}

const Event* find(const std::vector<Event>& v, EventKind kind, size_t nth = 0) {
    for (const Event& e : v)
        if (e.kind == kind && nth-- == 0)
            return &e;
    return nullptr;
}

bool has_done(const Seen& s) { return find(s.a, EventKind::EXCHANGE_DONE) != nullptr; }

}  // namespace

static TestSuite burst_transceiver_exchange_suite("BurstTransceiverExchange", [](Tester& it) {
    it("step 2 end to end: A's exchange job is answered by B; the ACK found by A's RX chain ends the exchange ACKED, all three codewords confirmed, free at the ACK's end + TA / 2; A does not hear itself (marks), the driver is on only inside the window", [] {
        BurstTransceiver a = assert_ok("A", BurstTransceiver::create(config_of(true, 300, 60)));
        BurstTransceiver b = assert_ok("B", BurstTransceiver::create(config_of(true, 300, 60)));
        assert_ok("A settings", a.set_settings(station("OE3TEC", false)));
        assert_ok("B settings", b.set_settings(station("OE3BBB", true)));
        const SubmitResult sr = assert_ok("submit", a.submit_burst(exchange_job(60000, 77, true, 2)));
        assert_true("queued", sr.status == SubmitStatus::QUEUED);
        const Seen s = run_duplex(a, b, 0.05f, 1500, [](const Seen& x) { return has_done(x); });
        const Event* done = find(s.a, EventKind::EXCHANGE_DONE);
        assert_true("EXCHANGE_DONE on A", done != nullptr);
        expect_true("ACKED", done->exchange.status == ExchangeStatus::ACKED && done->exchange.cancel == ExchangeCancel::NONE);
        expect_equals("one transmission", 1, done->exchange.transmissions);
        expect_equals("all codewords confirmed", 0x7, done->exchange.confirmed_mask);
        expect_equals("job id", sr.id, done->exchange.job_id);
        expect_equals("first start", 60000, done->exchange.first_start.index());
        expect_equals("last end = start + the burst", 60000 + sr.device_samples, done->exchange.last_end.index());
        const Event* acked = find(s.b, EventKind::ACK_SENT);
        assert_true("B sent the ACK", acked != nullptr);
        expect_true("the ACK followed the burst", acked->ack.ack_start > done->exchange.last_end);
        printf("      free_at %lld, ack_end(B) %lld, diff %lld\n", static_cast<long long>(done->exchange.free_at.index()), static_cast<long long>(acked->ack.ack_end.index()),
               static_cast<long long>(done->exchange.free_at.index() - (TA + 1) / 2 - acked->ack.ack_end.index()));
        expect_true("A saw the ACK end where B put it (within 250 samples: the receiver puts the end 165 samples early, the adapters' tails)", std::abs(done->exchange.free_at.index() - (TA + 1) / 2 - acked->ack.ack_end.index()) <= 250);
        expect_equals("no ACK lost", 0, a.counters().rx_received_acks_dropped);
        // A heard B's ACK and nothing of its own burst
        int32_t own = 0, theirs = 0;
        for (const Event& e : s.a)
            if (e.kind == EventKind::BURST_RECEIVED && e.burst.header_ok) {
                if (e.burst.header.type == TYPE_ACK)
                    theirs++;
                else
                    own++;
            }
        expect_equals("A heard B's ACK", 1, theirs);
        expect_equals("A did not hear its own data burst through the leak", 0, own);
        expect_true("the own burst's edge was skipped", a.counters().rx_edges_own >= 1);
        // the front end of A: one window around the burst
        const FrontEnd& f = a.tx_path().front_end();
        assert_equals("two actions", 2, f.logged());
        expect_true("driver on 300 before the start", f.record(0).action == FrontEndAction::TX_DRIVER_ON && f.record(0).due.index() == 60000 - 300);
        expect_true("driver off 60 after the end", f.record(1).action == FrontEndAction::TX_DRIVER_OFF && f.record(1).due.index() == 60000 + sr.device_samples + 60);
    });
    it("B's ACKs off: no ACK, A repeats after the time-out and gives up (GAVE_UP_NO_ACK); the delay of the repeat after the bound is the receiver's detection lag", [] {
        BurstTransceiver a = assert_ok("A", BurstTransceiver::create(config_of(true, 0, 0)));
        BurstTransceiver b = assert_ok("B", BurstTransceiver::create(config_of(true, 0, 0)));
        assert_ok("A settings", a.set_settings(station("OE3TEC", false)));
        assert_ok("B settings", b.set_settings(station("OE3BBB", false)));
        const SubmitResult sr = assert_ok("submit", a.submit_burst(exchange_job(60000, 78, true, 1)));
        const Seen s = run_duplex(a, b, 0.0f, 3000, [](const Seen& x) { return has_done(x); });
        const Event* done = find(s.a, EventKind::EXCHANGE_DONE);
        assert_true("EXCHANGE_DONE on A", done != nullptr);
        expect_true("GAVE_UP_NO_ACK", done->exchange.status == ExchangeStatus::GAVE_UP_NO_ACK);
        expect_equals("two transmissions", 2, done->exchange.transmissions);
        expect_equals("nothing confirmed", 0, done->exchange.confirmed_mask);
        expect_true("B sent no ACK", find(s.b, EventKind::ACK_SENT) == nullptr);
        const int64_t end1 = 60000 + sr.device_samples;
        Header h = header_defaults();
        h.mode = 6;
        h.length = static_cast<uint16_t>(assert_ok("payload_length", payload_length(1200)));
        const int64_t d1 = end1 + late_ack_bound(h, station("OE3TEC", false)).count();
        const int64_t start2 = done->exchange.last_end.index() - sr.device_samples;
        expect_true("the repeat is not before the bound", start2 >= d1);
        const double lag_ms = 1000.0 * static_cast<double>(start2 - d1) / RATE;
        expect_true("it follows within the detection lag of the chain (below 250 ms)", lag_ms < 250.0);
        printf("      (time-out: the repeat started %.1f ms after the bound; the model of run_exchange starts it AT the bound)\n", lag_ms);
        expect_equals("free_at = the second bound", done->exchange.free_at.index(), done->exchange.last_end.index() + late_ack_bound(h, station("OE3TEC", false)).count());
    });
    it("next_tx_event (task 0098 F.1): none when idle; the end of the ACK slot while the exchange waits for its ACK (first transmission end + the late-ACK bound); none again once it is over", [] {
        BurstTransceiver a = assert_ok("A", BurstTransceiver::create(config_of(true, 0, 0)));
        BurstTransceiver b = assert_ok("B", BurstTransceiver::create(config_of(true, 0, 0)));
        assert_ok("A settings", a.set_settings(station("OE3TEC", false)));
        assert_ok("B settings", b.set_settings(station("OE3BBB", false)));
        DeviceSample at;
        expect_true("idle: no event", !a.next_tx_event(at));
        const SubmitResult sr = assert_ok("submit", a.submit_burst(exchange_job(60000, 80, true, 0)));
        Header h = header_defaults();
        h.mode = 6;
        h.length = static_cast<uint16_t>(assert_ok("payload_length", payload_length(1200)));
        const int64_t bound = 60000 + sr.device_samples + late_ack_bound(h, station("OE3TEC", false)).count();
        assert_true("waiting: an event", a.next_tx_event(at));
        expect_equals("the end of the ACK slot", bound, at.index());
        const Seen s = run_duplex(a, b, 0.0f, 3000, [](const Seen& x) { return has_done(x); });
        assert_true("EXCHANGE_DONE", find(s.a, EventKind::EXCHANGE_DONE) != nullptr);
        expect_true("over: no event", !a.next_tx_event(at));
    });
    it("marking off: the layer hears itself (A's own data burst through the leak is received: the loop check of part E.3)", [] {
        BurstTransceiver a = assert_ok("A", BurstTransceiver::create(config_of(false, 0, 0)));
        BurstTransceiver b = assert_ok("B", BurstTransceiver::create(config_of(true, 0, 0)));
        assert_ok("A settings", a.set_settings(station("OE3TEC", false)));
        assert_ok("B settings", b.set_settings(station("OE3BBB", false)));
        assert_ok("submit", a.submit_burst(exchange_job(60000, 79, false, 0)));
        const Seen s = run_duplex(a, b, 0.05f, 700, [](const Seen&) { return false; });
        int32_t own = 0;
        for (const Event& e : s.a)
            if (e.kind == EventKind::BURST_RECEIVED && e.burst.header_ok && e.burst.header.seq == 79 && e.burst.status == DemodStatus::PAYLOAD_DECODED)
                own++;
        expect_equals("A heard its own burst", 1, own);
        expect_equals("no mark was taken", 0, a.counters().rx_own_marks);
        expect_equals("A's mark queue was never used", 0, a.counters().tx.own_marks_posted);
    });
});
