// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// TxPath (task 0096 A): a job is built and placed at its own start (the samples are BurstBuilder + TxRateAdapter output), the front end is switched around
// it; an ACK request is decided (decide_ack), timed (ack_timing, the decode latency model) and placed with an ACK_SENT event; every refusal is counted by its
// status (NO_ACKS_DISABLED, ACK position behind the read position, ACK overlapping a burst of ours with a STATUS event); the late flag; the two request queues
// are served oldest source first (the RX stage's queue first).
#include "transceiver/tx_path.h"

#include <complex>
#include <cstring>
#include <string>

#include "base/buffer.h"
#include "base/closed_types.h"
#include "base/seqlock_cell.h"
#include "dsp/tx_rate_adapter.h"
#include "exchange/ack_decision.h"
#include "exchange/ack_timing.h"
#include "frame/header.h"
#include "frame/payload.h"
#include "modem_constants.h"
#include "test_framework.h"
#include "transceiver/ack_request_queue.h"
#include "transceiver/event_queue.h"
#include "transceiver/sample_ring.h"
#include "transceiver/tx_job_queue.h"
#include "tx/burst.h"
#include "tx/burst_stages.h"

using namespace modem;
using namespace test_framework;

namespace {

typedef std::complex<float> Cf;

constexpr int32_t RATE = 150000;
constexpr int32_t RING = 600000;
constexpr int64_t DRIVER_LEAD = 300, PA_LEAD = 100, TAIL = 50;
constexpr int64_t TA = 2727, ACK_SAMPLES = 7490, MARGIN = 1920;

AddressHash hash_of(const char* t) {
    return assert_ok(std::string("callsign_hash of ") + t, callsign_hash(Span<const uint8_t>(reinterpret_cast<const uint8_t*>(t), static_cast<ptrdiff_t>(strlen(t)))));
}

void set_field(Callsign& field, const char* base) {
    const size_t n = strlen(base);
    for (size_t i = 0; i < CALLSIGN_FIELD_LEN; i++)
        field.bytes[i] = i < n ? static_cast<uint8_t>(base[i]) : static_cast<uint8_t>(' ');
}

// station OE3BBB, ACKs on
Settings station() {
    Settings s{};
    s.acks_enabled = true;
    s.answer_header_only = true;
    s.n_local_calls = 1;
    set_field(s.local_calls[0].base, "OE3BBB");
    s.local_calls[0].address_hash = hash_of("OE3BBB");
    s.turnaround = DeviceSampleCount(TA);
    s.ack_duration = DeviceSampleCount(ACK_SAMPLES);
    s.decode.margin = DeviceSampleCount(MARGIN);
    s.answer_expiry = DeviceSampleCount(400000);
    return s;
}

// a data burst of OE3AAA to OE3BBB with 3 codewords (1200 user bytes), all decoded, the ACK flag set, ending at `end`
AckCandidate burst_to_us(int64_t end, uint16_t seq) {
    AckCandidate c{};
    c.header = header_defaults();
    set_field(c.header.source, "OE3AAA");
    c.header.dest = hash_of("OE3BBB");
    c.header.seq = seq;
    c.header.mode = 6;
    c.header.length = static_cast<uint16_t>(assert_ok("payload_length", payload_length(1200)));
    c.header.crc_ok = true;
    c.payload_demodulated = true;
    c.cw_ok = 0x7;
    c.codeword0_head[0] = 0x80;   // ACK_FLAG 0x8000 in the offset field of codeword 0
    c.codeword0_head[1] = 0x00;
    c.sinr_payload_db = 18.0;
    c.sinr_pilot_db = 18.0;
    c.sinr_header_db = 18.0;
    c.burst_end = DeviceSample(end);
    return c;
}

struct Parts {
    SeqlockCell<Settings> cell;
    AckRequestQueue from_rx;
    AckRequestQueue from_decode;
    TxJobQueue jobs;
    TxRing ring;
    EventQueue events;
    explicit Parts(const Settings& s)
        : cell(s),
          from_rx(assert_ok("from_rx", AckRequestQueue::create(8))),
          from_decode(assert_ok("from_decode", AckRequestQueue::create(8))),
          jobs(assert_ok("jobs", TxJobQueue::create(4))),
          ring(assert_ok("ring", TxRing::create(RING))),
          events(assert_ok("events", EventQueue::create(EventQueueConfig{16, 16}))) {}
};

TxPath make_path(Parts& p, bool pa_fitted) {
    const TxPathConfig config{RATE, 8, 16, DeviceSampleCount(DRIVER_LEAD), DeviceSampleCount(PA_LEAD), DeviceSampleCount(TAIL), pa_fitted};
    return assert_ok("TxPath", TxPath::create(config, NonNull<const SeqlockCell<Settings>>(p.cell), NonNull<AckRequestQueue>(p.from_rx), NonNull<AckRequestQueue>(p.from_decode),
                                              NonNull<TxJobQueue>(p.jobs), NonNull<TxRing>(p.ring), NonNull<EventQueue>(p.events)));
}

TxPath make_path_with_lead(Parts& p, bool pa_fitted, int64_t tx_lead) {
    TxPathConfig config{RATE, 8, 16, DeviceSampleCount(DRIVER_LEAD), DeviceSampleCount(PA_LEAD), DeviceSampleCount(TAIL), pa_fitted};
    config.tx_lead = DeviceSampleCount(tx_lead);
    return assert_ok("TxPath", TxPath::create(config, NonNull<const SeqlockCell<Settings>>(p.cell), NonNull<AckRequestQueue>(p.from_rx), NonNull<AckRequestQueue>(p.from_decode),
                                              NonNull<TxJobQueue>(p.jobs), NonNull<TxRing>(p.ring), NonNull<EventQueue>(p.events)));
}

TxJob data_job(int64_t start, uint16_t seq, int32_t n_user) {
    TxJob job{};
    job.header = header_defaults();
    job.header.type = TYPE_DATA;
    job.header.dest = AddressHash(0x1234);
    job.header.seq = seq;
    assert_ok("source", header_set_source(job.header, Span<const uint8_t>(reinterpret_cast<const uint8_t*>("OE3TEC"), 6)));
    job.has_payload = true;
    job.mode = 6;
    job.rate = 0;
    job.n_user = n_user;
    for (int32_t i = 0; i < n_user; i++)
        job.user[i] = static_cast<uint8_t>((i * 37 + seq * 11 + 5) & 0xFF);
    job.start = DeviceSample(start);
    job.id = 1;
    return job;
}

// The device-rate samples of a burst, made with the calls of TxPath::handle_job / handle_ack_request.
Buffer<Cf> device_burst(const Header& header, bool has_payload, int32_t mode, int32_t rate, const uint8_t* user, int32_t n_user) {
    BurstBuilder builder = assert_ok("builder", BurstBuilder::create(MAX_USER_BYTES, KAISER_BETA));
    TxRateAdapter adapter = assert_ok("adapter", TxRateAdapter::create(RATE));
    const int32_t n = assert_ok("burst_length", builder.burst_length(has_payload, mode, rate, has_payload ? n_user : 1));
    Buffer<Cf> core = assert_ok("core", Buffer<Cf>::create(n));
    assert_ok("build", builder.build_burst(header, has_payload, mode, rate, has_payload ? Span<const uint8_t>(user, n_user) : Span<const uint8_t>(), burst_render_defaults(), core.span()));
    Buffer<Cf> dev = assert_ok("device", Buffer<Cf>::create(adapter.output_length(n)));
    adapter.resample(core.const_span(), 0, dev.span());
    return dev;
}

// Reads `n` samples of the ring from its read position on.
Buffer<Cf> read_ring(TxRing& ring, int64_t n) {
    Buffer<Cf> out = assert_ok("read buffer", Buffer<Cf>::create(n));
    ring.read(out.span());
    return out;
}

bool same_samples(const Buffer<Cf>& a, int64_t a_at, const Buffer<Cf>& b) {
    for (ptrdiff_t i = 0; i < b.size(); i++)
        if (a[a_at + i] != b[i])
            return false;
    return true;
}

bool all_zero(const Buffer<Cf>& a, int64_t from, int64_t to) {
    for (int64_t i = from; i < to; i++)
        if (a[i] != Cf(0.0f, 0.0f))
            return false;
    return true;
}

void post_request(AckRequestQueue& q, const AckCandidate& c, int64_t ready) {
    AckRequest r{};
    r.candidate = c;
    r.ready = DeviceSample(ready);
    expect_true("request queued", q.push(r));
}

// The ACK burst the decision of `c` under `s` produces (a fresh table: the decision is the same for a first request).
Buffer<Cf> expected_ack(const AckCandidate& c, const Settings& s, Header& header_out) {
    AnswerTable table = assert_ok("table", AnswerTable::create(8));
    const AckDecision d = decide_ack(c, table, s);
    expect_true("the reference decision succeeds", d.succeeded());
    header_out = ack_header(c, d, s);
    return device_burst(header_out, false, 0, 0, nullptr, 0);
}

}  // namespace

static TestSuite tx_path_suite("TxPath", [](Tester& it) {
    it("a job is placed at its start: the samples are the builder's burst through the TX rate adapter, zeros around it", [] {
        Parts p(station());
        TxPath path = make_path(p, true);
        TxJob job = data_job(40000, 7, 100);
        const Buffer<Cf> expected = device_burst(job.header, true, job.mode, job.rate, job.user, job.n_user);
        expect_equals("device_length matches the adapter", static_cast<int64_t>(expected.size()), path.device_length(assert_ok("core_length", path.core_length(job))));
        expect_true("the job queue accepts it", p.jobs.push(job));
        assert_no_error("service", path.service(DeviceSample(1000)));
        expect_equals("jobs_built", 1, path.counters().jobs_built);
        expect_equals("jobs_refused", 0, path.counters().jobs_refused);
        expect_equals("the queue is empty", 0, p.jobs.size());
        expect_equals("placed_end = start + burst", 40000 + expected.size(), p.ring.placed_end().index());
        const int64_t total = 40000 + expected.size() + 100;
        Buffer<Cf> out = read_ring(p.ring, total);
        expect_true("silence before the start", all_zero(out, 0, 40000));
        expect_true("the burst samples at the start", same_samples(out, 40000, expected));
        expect_true("silence after the burst", all_zero(out, 40000 + expected.size(), total));
        Event e;
        expect_true("a job placed raises no event", !p.events.pop(Producer::TX_PATH, e));
    });
    it("a header-only job (no payload) is built and placed too", [] {
        Parts p(station());
        TxPath path = make_path(p, false);
        TxJob job = data_job(5000, 3, 0);
        job.has_payload = false;
        const Buffer<Cf> expected = device_burst(job.header, false, 0, 0, nullptr, 0);
        expect_true("pushed", p.jobs.push(job));
        assert_no_error("service", path.service(DeviceSample(0)));
        expect_equals("jobs_built", 1, path.counters().jobs_built);
        Buffer<Cf> out = read_ring(p.ring, 5000 + expected.size());
        expect_true("the burst samples", same_samples(out, 5000, expected));
    });
    it("the front end around a job: driver on and PA on before the first sample, PA off and driver off after the last sample plus the tail", [] {
        Parts p(station());
        TxPath path = make_path(p, true);
        TxJob job = data_job(40000, 7, 100);
        const int64_t n_device = device_burst(job.header, true, job.mode, job.rate, job.user, job.n_user).size();
        expect_true("pushed", p.jobs.push(job));
        assert_no_error("service", path.service(DeviceSample(0)));
        const FrontEnd& f = path.front_end();
        assert_equals("four actions", 4, f.logged());
        expect_true("0 is TX_DRIVER_ON", f.record(0).action == FrontEndAction::TX_DRIVER_ON);
        expect_true("1 is PA_ON", f.record(1).action == FrontEndAction::PA_ON);
        expect_true("2 is PA_OFF", f.record(2).action == FrontEndAction::PA_OFF);
        expect_true("3 is TX_DRIVER_OFF", f.record(3).action == FrontEndAction::TX_DRIVER_OFF);
        expect_equals("driver on", 40000 - DRIVER_LEAD, f.record(0).due.index());
        expect_equals("PA on", 40000 - PA_LEAD, f.record(1).due.index());
        expect_equals("PA off", 40000 + n_device + TAIL, f.record(2).due.index());
        expect_equals("driver off", 40000 + n_device + TAIL, f.record(3).due.index());
    });
    it("without a PA only the driver is switched", [] {
        Parts p(station());
        TxPath path = make_path(p, false);
        expect_true("pushed", p.jobs.push(data_job(1000, 1, 20)));
        assert_no_error("service", path.service(DeviceSample(0)));
        assert_equals("two actions", 2, path.front_end().logged());
        expect_true("driver on", path.front_end().record(0).action == FrontEndAction::TX_DRIVER_ON);
        expect_true("driver off", path.front_end().record(1).action == FrontEndAction::TX_DRIVER_OFF);
    });
    it("a job behind the read position or overlapping an earlier one is refused, counted and reported as an ERROR event; the front end is not switched", [] {
        Parts p(station());
        TxPath path = make_path(p, true);
        p.ring.skip_to(DeviceSample(50000));
        expect_true("pushed", p.jobs.push(data_job(40000, 1, 20)));
        assert_no_error("service", path.service(DeviceSample(50000)));
        expect_equals("jobs_refused", 1, path.counters().jobs_refused);
        expect_equals("jobs_built", 0, path.counters().jobs_built);
        expect_equals("front end untouched", 0, path.front_end().logged());
        Event e;
        assert_true("an event", p.events.pop(Producer::TX_PATH, e));
        expect_true("an ERROR", e.kind == EventKind::ERROR);
        expect_true("CALL_ORDER for a position behind the read position", e.error.code == ErrorCode::CALL_ORDER);
        expect_equals("value = the job id", 1, e.error.value);
        expect_equals("time stamp = the counter of the call", 50000, e.sample.index());
        expect_true("two jobs at the same start", p.jobs.push(data_job(60000, 2, 20)) && p.jobs.push(data_job(60010, 3, 20)));
        assert_no_error("service", path.service(DeviceSample(50000)));
        expect_equals("one built, one refused", 1, path.counters().jobs_built);
        expect_equals("jobs_refused", 2, path.counters().jobs_refused);
    });
    it("an unbuildable job (payload mode out of range) is counted as refused and as a build error", [] {
        Parts p(station());
        TxPath path = make_path(p, true);
        TxJob job = data_job(1000, 1, 20);
        job.mode = 14;
        expect_true("core_length refuses it", path.core_length(job).is_error());
        expect_true("pushed", p.jobs.push(job));
        assert_no_error("service", path.service(DeviceSample(0)));
        expect_equals("jobs_refused", 1, path.counters().jobs_refused);
        expect_equals("build_errors", 1, path.counters().build_errors);
        expect_equals("nothing placed", 0, p.ring.placed_end().index());
    });
    it("max_device_length is the longest burst at the device rate", [] {
        Parts p(station());
        TxPath path = make_path(p, true);
        const int32_t longest = assert_ok("max_device_length", path.max_device_length());
        TxJob job = data_job(0, 1, MAX_USER_BYTES);
        job.mode = 0;
        job.rate = 2;
        const int32_t core = assert_ok("core_length", path.core_length(job));
        expect_true("a slow long burst fits", path.device_length(core) <= longest);
        expect_true("it is long", longest > RATE);
    });
    it("an ACK request is decided and placed at the earliest start (burst end + ceil(TA / 2)) with an ACK_SENT event of the decision's fields", [] {
        const Settings s = station();
        Parts p(s);
        TxPath path = make_path(p, true);
        const AckCandidate c = burst_to_us(1000, 42);
        post_request(p.from_rx, c, 1000);   // ready at the end of the burst: the earliest start decides
        Header ack;
        const Buffer<Cf> expected = expected_ack(c, s, ack);
        assert_no_error("service", path.service(DeviceSample(1000)));
        const int64_t start = 1000 + (TA + 1) / 2;
        expect_equals("acks_sent", 1, path.counters().acks_sent);
        expect_equals("not late", 0, path.counters().acks_late);
        expect_equals("decision counter ANSWER_FLAG", 1, path.counters().decisions[static_cast<int32_t>(AckStatus::ANSWER_FLAG)]);
        expect_equals("placed_end", start + expected.size(), p.ring.placed_end().index());
        Buffer<Cf> out = read_ring(p.ring, start + expected.size());
        expect_true("silence before the ACK", all_zero(out, 0, start));
        expect_true("the ACK samples at the start", same_samples(out, start, expected));
        Event e;
        assert_true("an event", p.events.pop(Producer::TX_PATH, e));
        expect_true("ACK_SENT", e.kind == EventKind::ACK_SENT);
        expect_equals("sample = start", start, e.sample.index());
        expect_equals("ack_start", start, e.ack.ack_start.index());
        expect_equals("ack_end", start + expected.size(), e.ack.ack_end.index());
        expect_equals("burst_end", 1000, e.ack.burst_end.index());
        expect_equals("seq", 42, e.ack.seq);
        expect_equals("bitmap marks the three received codewords", 0x7, e.ack.bitmap);
        expect_equals("bitmap equals the header's", ack.ack, e.ack.bitmap);
        expect_equals("dest is the hash of the full source call", hash_of("OE3AAA").value(), e.ack.ack_dest.value());
        expect_equals("sinr code", ack.sinr, e.ack.sinr_code);
        expect_true("decision", e.ack.decision == AckStatus::ANSWER_FLAG);
        expect_true("not late", !e.ack.late);
        expect_true("only one event", !p.events.pop(Producer::TX_PATH, e));
        const FrontEnd& f = path.front_end();
        assert_equals("front end actions", 4, f.logged());
        expect_equals("driver on", start - DRIVER_LEAD, f.record(0).due.index());
        expect_equals("driver off", start + expected.size() + TAIL, f.record(3).due.index());
    });
    it("a later decode-ready time moves the start to ready + decode latency; a late start is flagged and counted, and sent all the same", [] {
        const Settings s = station();
        Parts p(s);
        TxPath path = make_path(p, true);
        const AckCandidate c = burst_to_us(1000, 5);
        path.set_decode_latency(DeviceSampleCount(3000));
        expect_equals("the latency is stored", 3000, path.decode_latency().count());
        post_request(p.from_rx, c, 2000);   // ready + latency = 5000 > earliest 2364
        assert_no_error("service", path.service(DeviceSample(2000)));
        const AckTiming timing = ack_timing(c, s);
        expect_equals("the earliest start", 1000 + (TA + 1) / 2, timing.earliest_start.index());
        Event e;
        assert_true("an event", p.events.pop(Producer::TX_PATH, e));
        expect_equals("start = ready + latency", 5000, e.ack.ack_start.index());
        expect_equals("late flag as ack_is_late says", ack_is_late(c, DeviceSample(5000), s), e.ack.late);
        // a start beyond late_after: burst end + TA + ACK + m - ACK = 1000 + 2727 + 1920 = 5647 (the decode model is zero)
        post_request(p.from_rx, burst_to_us(100000, 6), 100000);
        path.set_decode_latency(DeviceSampleCount(100000));
        post_request(p.from_decode, burst_to_us(300000, 8), 300000);
        assert_no_error("service", path.service(DeviceSample(300000)));
        // the first request of this call (burst end 100000) starts at 100000 + 100000 = 200000: later than its bound
        assert_true("late event", p.events.pop(Producer::TX_PATH, e));
        expect_true("ACK_SENT", e.kind == EventKind::ACK_SENT);
        expect_equals("start", 200000, e.ack.ack_start.index());
        expect_true("late", e.ack.late);
        expect_equals("acks_late counted (both of this call started after their bound)", 2, path.counters().acks_late);
        expect_equals("acks_sent counts the late one too", 3, path.counters().acks_sent);
        expect_true("it is on the air all the same", p.ring.placed_end().index() > 200000);
    });
    it("the RX stage's queue is served before the decode worker's", [] {
        const Settings s = station();
        Parts p(s);
        TxPath path = make_path(p, false);
        post_request(p.from_decode, burst_to_us(50000, 11), 50000);
        post_request(p.from_rx, burst_to_us(1000, 10), 1000);
        assert_no_error("service", path.service(DeviceSample(50000)));
        Event first, second;
        assert_true("first", p.events.pop(Producer::TX_PATH, first));
        assert_true("second", p.events.pop(Producer::TX_PATH, second));
        expect_equals("the RX stage's request (seq 10) first", 10, first.ack.seq);
        expect_equals("then the worker's (seq 11)", 11, second.ack.seq);
        expect_equals("both queues are empty", 0, p.from_rx.size() + p.from_decode.size());
    });
    it("acks_enabled false: no ACK, counted as NO_ACKS_DISABLED, nothing placed, no event", [] {
        Settings s = station();
        s.acks_enabled = false;
        Parts p(s);
        TxPath path = make_path(p, true);
        post_request(p.from_rx, burst_to_us(1000, 1), 1000);
        assert_no_error("service", path.service(DeviceSample(1000)));
        expect_equals("NO_ACKS_DISABLED", 1, path.counters().decisions[static_cast<int32_t>(AckStatus::NO_ACKS_DISABLED)]);
        expect_equals("acks_sent", 0, path.counters().acks_sent);
        expect_equals("nothing placed", 0, p.ring.placed_end().index());
        expect_equals("front end untouched", 0, path.front_end().logged());
        Event e;
        expect_true("no event", !p.events.pop(Producer::TX_PATH, e));
    });
    it("a request for another station is refused by its status (NO_NOT_ADDRESSED) and counted", [] {
        Parts p(station());
        TxPath path = make_path(p, true);
        AckCandidate c = burst_to_us(1000, 1);
        c.header.dest = hash_of("OE3ZZZ");
        post_request(p.from_rx, c, 1000);
        assert_no_error("service", path.service(DeviceSample(1000)));
        expect_equals("NO_NOT_ADDRESSED", 1, path.counters().decisions[static_cast<int32_t>(AckStatus::NO_NOT_ADDRESSED)]);
        expect_equals("acks_sent", 0, path.counters().acks_sent);
    });
    it("an ACK behind the TX read position is moved to the earliest writable sample and counted, never dropped (task 0098 B)", [] {
        Parts p(station());
        TxPath path = make_path(p, true);
        p.ring.skip_to(DeviceSample(50000));
        post_request(p.from_rx, burst_to_us(1000, 1), 1000);
        assert_no_error("service", path.service(DeviceSample(50000)));
        expect_equals("acks_moved_late", 1, path.counters().acks_moved_late);
        expect_equals("acks_dropped_capacity", 0, path.counters().acks_dropped_capacity);
        expect_equals("acks_dropped_busy", 0, path.counters().acks_dropped_busy);
        expect_equals("acks_sent", 1, path.counters().acks_sent);
        Event e;
        assert_true("an event", p.events.pop(Producer::TX_PATH, e));
        expect_true("ACK_SENT", e.kind == EventKind::ACK_SENT);
        expect_true("moved_late", e.ack.moved_late);
        expect_equals("planned start = the intended start", 1000 + (TA + 1) / 2, e.ack.planned_start.index());
        expect_true("the actual start is the read position (50000) at the earliest", e.ack.ack_start.index() >= 50000);
        expect_true("planned and actual differ", e.ack.ack_start > e.ack.planned_start);
        expect_true("late flag judged on the actual start", e.ack.late);
    });
    it("with a TX lead (counter + lead is the read position): an ACK planned inside the lead goes out at counter + lead at the earliest, the driver and PA ON actions not due before the counter", [] {
        constexpr int64_t LEAD = 4000;
        Parts p(station());
        TxPath path = make_path_with_lead(p, true, LEAD);
        p.ring.skip_to(DeviceSample(1000 + LEAD));                 // the I/O thread's read position at counter 1000
        post_request(p.from_rx, burst_to_us(1000, 1), 1000);       // planned about 1000 + (TA + 1) / 2
        assert_no_error("service", path.service(DeviceSample(1000)));
        expect_equals("acks_moved_late", 1, path.counters().acks_moved_late);
        expect_equals("acks_sent", 1, path.counters().acks_sent);
        Event e;
        assert_true("an event", p.events.pop(Producer::TX_PATH, e));
        expect_true("ACK_SENT", e.kind == EventKind::ACK_SENT);
        expect_true("moved_late", e.ack.moved_late);
        expect_true("planned start inside the lead", e.ack.planned_start.index() < 1000 + LEAD);
        expect_true("the moved start is at or after counter + lead", e.ack.ack_start.index() >= 1000 + LEAD);
        const FrontEnd& f = path.front_end();
        assert_true("front end actions logged", f.logged() >= 2);
        expect_true("driver ON not due before the counter", f.record(0).due.index() >= 1000);
        expect_true("PA ON not due before the counter", f.record(1).due.index() >= 1000);
        expect_true("driver ON is due at start - lead", f.record(0).due.index() == e.ack.ack_start.index() - DRIVER_LEAD);
    });
    it("an ACK that is not behind the read position is not moved", [] {
        Parts p(station());
        TxPath path = make_path(p, true);
        post_request(p.from_rx, burst_to_us(1000, 1), 1000);
        assert_no_error("service", path.service(DeviceSample(1000)));
        expect_equals("acks_moved_late", 0, path.counters().acks_moved_late);
        Event e;
        assert_true("an event", p.events.pop(Producer::TX_PATH, e));
        expect_true("not moved", !e.ack.moved_late);
        expect_equals("planned = actual", e.ack.planned_start.index(), e.ack.ack_start.index());
    });
    it("an ACK beyond the ring's capacity is dropped (acks_dropped_capacity)", [] {
        Parts p(station());
        TxPath path = make_path(p, true);
        post_request(p.from_rx, burst_to_us(RING, 1), RING);   // start RING + 1364: the end is beyond the capacity
        assert_no_error("service", path.service(DeviceSample(RING)));
        expect_equals("acks_dropped_capacity", 1, path.counters().acks_dropped_capacity);
        Event e;
        assert_true("an event", p.events.pop(Producer::TX_PATH, e));
        expect_true("ABOVE_CAPACITY", e.error.code == ErrorCode::ABOVE_CAPACITY);
    });
    it("an ACK overlapping a burst of ours is dropped: acks_dropped_busy and a STATUS event ACK_DROPPED_TX_BUSY; the burst stays intact", [] {
        Parts p(station());
        TxPath path = make_path(p, true);
        TxJob job = data_job(2000, 1, 600);
        const Buffer<Cf> expected = device_burst(job.header, true, job.mode, job.rate, job.user, job.n_user);
        expect_true("job pushed", p.jobs.push(job));
        assert_no_error("service the job", path.service(DeviceSample(0)));
        expect_equals("jobs_built", 1, path.counters().jobs_built);
        const int32_t logged = path.front_end().logged();
        post_request(p.from_rx, burst_to_us(1000, 2), 1000);   // start 2364: inside our burst
        assert_no_error("service the ACK", path.service(DeviceSample(1000)));
        expect_equals("acks_dropped_busy", 1, path.counters().acks_dropped_busy);
        expect_equals("acks_moved_late", 0, path.counters().acks_moved_late);
        expect_equals("acks_sent", 0, path.counters().acks_sent);
        expect_equals("the front end got nothing for the dropped ACK", logged, path.front_end().logged());
        Event e;
        assert_true("an event", p.events.pop(Producer::TX_PATH, e));
        expect_true("STATUS", e.kind == EventKind::STATUS);
        expect_true("ACK_DROPPED_TX_BUSY", e.status.code == StatusCode::ACK_DROPPED_TX_BUSY);
        expect_equals("value = the intended start", 1000 + (TA + 1) / 2, e.status.value);
        expect_true("only one event", !p.events.pop(Producer::TX_PATH, e));
        Buffer<Cf> out = read_ring(p.ring, 2000 + expected.size());
        expect_true("our burst is unchanged", same_samples(out, 2000, expected));
    });
    it("the answered table: a repeat of the same burst is answered again (rule 5) and counted by its status", [] {
        Parts p(station());
        TxPath path = make_path(p, false);
        AckCandidate c = burst_to_us(1000, 9);
        post_request(p.from_rx, c, 1000);
        assert_no_error("service", path.service(DeviceSample(1000)));
        c.burst_end = DeviceSample(60000);
        c.codeword0_head[0] = 0;   // ACK flag clear this time: only the answered table can make it an answer
        post_request(p.from_rx, c, 60000);
        assert_no_error("service", path.service(DeviceSample(60000)));
        expect_equals("ANSWER_FLAG once", 1, path.counters().decisions[static_cast<int32_t>(AckStatus::ANSWER_FLAG)]);
        expect_equals("ANSWER_REPEAT once", 1, path.counters().decisions[static_cast<int32_t>(AckStatus::ANSWER_REPEAT)]);
        expect_equals("two ACKs sent", 2, path.counters().acks_sent);
        expect_equals("one table entry", 1, path.answered().live(DeviceSample(60000), DeviceSampleCount(400000)));
    });
});
