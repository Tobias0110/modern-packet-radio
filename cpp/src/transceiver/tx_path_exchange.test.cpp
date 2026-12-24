// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// TxPath, task 0097 D.2 - D.4. Suite "TxPathFrontEnd": the TX/RX switching sequence (driver on at start - driver lead, PA on at start - PA lead, PA off and driver off at end
// + tail; the earlier ON first; the windows of two bursts never overlap, so the driver is never off inside a burst and never on outside a window) and the own-transmission
// mark posted for every burst (interval, off switch, full queue refuses the burst). Suite "TxPathExchange": the sender's exchange on the TX path with the RX stage replaced
// by hand-made records (ReceivedAck, the frontier): the probe, the partial ACK and its repeat, the time-out, the order rule (an ACK that ends exactly at the bound is
// ACKED, one sample later takes the late path), no ACK requested, one exchange at a time, the probe-data chain, refusals, shutdown, ACKs that are not ours.
#include <complex>
#include <cstring>
#include <string>
#include <utility>
#include <vector>

#include "base/buffer.h"
#include "base/closed_types.h"
#include "base/seqlock_cell.h"
#include "dsp/tx_rate_adapter.h"
#include "exchange/ack_decision.h"
#include "exchange/ack_timing.h"
#include "exchange/exchange_sender.h"
#include "frame/header.h"
#include "frame/payload.h"
#include "modem_constants.h"
#include "test_framework.h"
#include "transceiver/ack_request_queue.h"
#include "transceiver/event_queue.h"
#include "transceiver/exchange_links.h"
#include "transceiver/sample_ring.h"
#include "transceiver/tx_job_queue.h"
#include "transceiver/tx_path.h"
#include "tx/burst.h"
#include "tx/burst_stages.h"

using namespace modem;
using namespace test_framework;

namespace {

typedef std::complex<float> Cf;

constexpr int32_t RATE = 150000;
constexpr int32_t RING = 600000;
constexpr int64_t TA = 2727, ACK_SAMPLES = 7490, MARGIN = 1920;
constexpr int64_t DRIVER_LEAD = 300, PA_LEAD = 100, TAIL = 50;

AddressHash hash_of(const char* t) {
    return assert_ok(std::string("callsign_hash of ") + t, callsign_hash(Span<const uint8_t>(reinterpret_cast<const uint8_t*>(t), static_cast<ptrdiff_t>(strlen(t)))));
}

void set_field(Callsign& field, const char* base) {
    const size_t n = strlen(base);
    for (size_t i = 0; i < CALLSIGN_FIELD_LEN; i++)
        field.bytes[i] = i < n ? static_cast<uint8_t>(base[i]) : static_cast<uint8_t>(' ');
}

// station OE3TEC (the sender), ACKs on
Settings station() {
    Settings s{};
    s.acks_enabled = true;
    s.answer_header_only = true;
    s.n_local_calls = 1;
    set_field(s.local_calls[0].base, "OE3TEC");
    s.local_calls[0].address_hash = hash_of("OE3TEC");
    s.turnaround = DeviceSampleCount(TA);
    s.ack_duration = DeviceSampleCount(ACK_SAMPLES);
    s.decode.margin = DeviceSampleCount(MARGIN);
    s.answer_expiry = DeviceSampleCount(400000);
    return s;
}

struct Parts {
    SeqlockCell<Settings> cell;
    AckRequestQueue from_rx;
    AckRequestQueue from_decode;
    TxJobQueue jobs;
    TxRing ring;
    EventQueue events;
    ExchangeLinks links;
    explicit Parts(const Settings& s, int32_t mark_depth = 8)
        : cell(s),
          from_rx(assert_ok("from_rx", AckRequestQueue::create(8))),
          from_decode(assert_ok("from_decode", AckRequestQueue::create(8))),
          jobs(assert_ok("jobs", TxJobQueue::create(4))),
          ring(assert_ok("ring", TxRing::create(RING))),
          events(assert_ok("events", EventQueue::create(EventQueueConfig{64, 64}))),
          links(assert_ok("acks", ReceivedAckQueue::create(8)), assert_ok("marks", OwnTxMarkQueue::create(mark_depth))) {}
};

struct PathOptions {
    bool pa_fitted = false;
    bool links = true;
    bool mark = true;
    int64_t driver_lead = DRIVER_LEAD;
    int64_t pa_lead = PA_LEAD;
};

TxPath make_path(Parts& p, const PathOptions& o) {
    TxPathConfig config{RATE, 8, 64, DeviceSampleCount(o.driver_lead), DeviceSampleCount(o.pa_lead), DeviceSampleCount(TAIL), o.pa_fitted};
    config.mark_own_tx = o.mark;
    TxPath path = assert_ok("TxPath", TxPath::create(config, NonNull<const SeqlockCell<Settings>>(p.cell), NonNull<AckRequestQueue>(p.from_rx), NonNull<AckRequestQueue>(p.from_decode),
                                                    NonNull<TxJobQueue>(p.jobs), NonNull<TxRing>(p.ring), NonNull<EventQueue>(p.events)));
    if (o.links)
        path.set_exchange_links(NonNull<ReceivedAckQueue>(p.links.acks), NonNull<OwnTxMarkQueue>(p.links.marks), NonNull<const SeqlockCell<DeviceSample>>(p.links.frontier));
    return path;
}

TxJob plain_job(int64_t start, uint16_t seq, int32_t n_user, int64_t id) {
    TxJob job{};
    job.header = header_defaults();
    job.header.type = TYPE_DATA;
    job.header.dest = hash_of("OE3BBB");
    job.header.seq = seq;
    assert_ok("source", header_set_source(job.header, Span<const uint8_t>(reinterpret_cast<const uint8_t*>("OE3TEC"), 6)));
    job.has_payload = n_user > 0;
    job.mode = 6;
    job.rate = 0;
    job.n_user = n_user;
    for (int32_t i = 0; i < n_user; i++)
        job.user[i] = static_cast<uint8_t>((i * 37 + seq * 11 + 5) & 0xFF);
    job.start = DeviceSample(start);
    job.id = id;
    return job;
}

// An exchange job: 1200 user bytes in three codewords of 400 (the equal split of the frame: 404 bytes on the air each), or a probe.
TxJob exchange_job(int64_t start, uint16_t seq, int64_t id, bool probe, bool ack_requested, int32_t retry_max) {
    TxJob job = plain_job(start, seq, probe ? 0 : 1200, id);
    job.exchange = true;
    job.ex.sender = hash_of("OE3TEC");
    job.ex.ack_requested = ack_requested;
    job.ex.retry_max = retry_max;
    job.ex.n_codewords = probe ? 0 : 3;
    for (int32_t c = 0; c < job.ex.n_codewords; c++)
        job.ex.codeword_bytes[c] = 400;
    return job;
}

Buffer<Cf> device_burst(const Header& header, bool has_payload, int32_t mode, int32_t rate, const uint8_t* user, int32_t n_user) {
    BurstBuilder builder = assert_ok("builder", BurstBuilder::create(MAX_USER_BYTES, KAISER_BETA));
    TxRateAdapter adapter = assert_ok("adapter", TxRateAdapter::create(RATE));
    const int32_t n = assert_ok("burst_length", builder.burst_length(has_payload, has_payload ? mode : 0, has_payload ? rate : 0, has_payload ? n_user : 1));
    Buffer<Cf> core = assert_ok("core", Buffer<Cf>::create(n));
    assert_ok("build", builder.build_burst(header, has_payload, has_payload ? mode : 0, has_payload ? rate : 0, has_payload ? Span<const uint8_t>(user, n_user) : Span<const uint8_t>(),
                                           burst_render_defaults(), core.span()));
    Buffer<Cf> dev = assert_ok("device", Buffer<Cf>::create(adapter.output_length(n)));
    adapter.resample(core.const_span(), 0, dev.span());
    return dev;
}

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

int64_t burst_samples(const TxJob& job) { return device_burst(job.header, job.has_payload, job.mode, job.rate, job.user, job.n_user).size(); }

ReceivedAck rx_ack(uint16_t seq, uint16_t bitmap, int64_t end, const char* from = "OE3BBB") {
    ReceivedAck a{};
    a.header = header_defaults();
    a.header.type = TYPE_ACK;
    set_field(a.header.source, from);
    a.header.dest = hash_of("OE3TEC");
    a.header.seq = seq;
    a.header.ack = bitmap;
    a.header.sinr = 120;
    a.header.crc_ok = true;
    a.end = DeviceSample(end);
    return a;
}

// the end of the ACK slot of a transmission of n_user_bytes of mode 6 (or a probe) that ends at burst_end: what ExchangeSender::on_transmitted computes
int64_t deadline_of(int64_t burst_end, bool probe, int32_t n_user_bytes) {
    Header h = header_defaults();
    h.mode = probe ? static_cast<uint8_t>(NO_PAYLOAD) : 6;
    h.rate = 0;
    h.length = probe ? 0 : static_cast<uint16_t>(assert_ok("payload_length", payload_length(n_user_bytes)));
    return burst_end + late_ack_bound(h, station()).count();
}

std::vector<Event> pop_all(Parts& p) {
    std::vector<Event> out;
    Event e;
    while (p.events.pop(Producer::TX_PATH, e))
        out.push_back(e);
    return out;
}

const Event* find(const std::vector<Event>& v, EventKind kind, size_t nth = 0) {
    for (const Event& e : v)
        if (e.kind == kind && nth-- == 0)
            return &e;
    return nullptr;
}

// The driver windows of the front end's log: (on, off) pairs; checks the sequence as it goes (alternating, due times never decreasing).
struct Windows {
    std::vector<std::pair<int64_t, int64_t>> driver, pa;
    bool well_formed = true;
};

Windows windows_of(const FrontEnd& f) {
    Windows w;
    bool driver_on = false, pa_on = false;
    int64_t driver_from = 0, pa_from = 0, last_due = INT64_MIN;
    for (int32_t i = 0; i < f.logged(); i++) {
        const FrontEndRecord r = f.record(i);
        if (r.due.index() < last_due)
            w.well_formed = false;
        last_due = r.due.index();
        switch (r.action) {
            case FrontEndAction::TX_DRIVER_ON:
                w.well_formed = w.well_formed && !driver_on;
                driver_on = true;
                driver_from = r.due.index();
                break;
            case FrontEndAction::TX_DRIVER_OFF:
                w.well_formed = w.well_formed && driver_on;
                driver_on = false;
                w.driver.push_back({driver_from, r.due.index()});
                break;
            case FrontEndAction::PA_ON:
                w.well_formed = w.well_formed && !pa_on;
                pa_on = true;
                pa_from = r.due.index();
                break;
            case FrontEndAction::PA_OFF:
                w.well_formed = w.well_formed && pa_on;
                pa_on = false;
                w.pa.push_back({pa_from, r.due.index()});
                break;
        }
    }
    w.well_formed = w.well_formed && !driver_on && !pa_on;
    return w;
}

}  // namespace

static TestSuite tx_path_front_end_suite("TxPathFrontEnd", [](Tester& it) {
    it("the PA lead is longer than the driver lead: the PA is switched on first, the log stays in due order, both are off at end + tail", [] {
        Parts p(station());
        PathOptions o;
        o.pa_fitted = true;
        o.driver_lead = 100;
        o.pa_lead = 300;
        TxPath path = make_path(p, o);
        TxJob job = plain_job(40000, 1, 100, 1);
        const int64_t n = burst_samples(job);
        expect_true("pushed", p.jobs.push(job));
        assert_no_error("service", path.service(DeviceSample(0)));
        const FrontEnd& f = path.front_end();
        assert_equals("four actions", 4, f.logged());
        expect_true("PA_ON first", f.record(0).action == FrontEndAction::PA_ON && f.record(0).due.index() == 40000 - 300);
        expect_true("then TX_DRIVER_ON", f.record(1).action == FrontEndAction::TX_DRIVER_ON && f.record(1).due.index() == 40000 - 100);
        expect_true("PA_OFF", f.record(2).action == FrontEndAction::PA_OFF && f.record(2).due.index() == 40000 + n + TAIL);
        expect_true("TX_DRIVER_OFF", f.record(3).action == FrontEndAction::TX_DRIVER_OFF && f.record(3).due.index() == 40000 + n + TAIL);
        const Windows w = windows_of(f);
        expect_true("a well formed sequence", w.well_formed);
        expect_equals("the window of the mark starts at the larger lead", 40000 - 300, [&] {
            OwnTxMark m{};
            return p.links.marks.pop(m) ? m.from.index() : -1;
        }());
    });
    it("the windows of two bursts never overlap: a burst that starts its window before the end of the previous one is refused (front_end_busy), at the first sample allowed it is placed; the log shows two disjoint driver windows", [] {
        Parts p(station());
        TxPath path = make_path(p, PathOptions());
        TxJob a = plain_job(40000, 1, 100, 1);
        const int64_t n = burst_samples(a);
        const int64_t a_end = 40000 + n;
        expect_true("A pushed", p.jobs.push(a));
        assert_no_error("service A", path.service(DeviceSample(0)));
        const int64_t first_ok = a_end + TAIL + DRIVER_LEAD;   // the window of B starts at its start - lead: it must not start before A's window ends
        TxJob b = plain_job(first_ok - 1, 2, 100, 2);
        expect_true("B pushed", p.jobs.push(b));
        assert_no_error("service B", path.service(DeviceSample(0)));
        expect_true("B is refused as overlapping", path.last_job_outcome() == TxJobOutcome::OVERLAPS);
        expect_equals("front_end_busy", 1, path.counters().front_end_busy);
        expect_equals("two actions only (A's)", 2, path.front_end().logged());
        expect_equals("nothing of B in the ring", a_end, p.ring.placed_end().index());
        TxJob c = plain_job(first_ok, 3, 100, 3);
        expect_true("C pushed", p.jobs.push(c));
        assert_no_error("service C", path.service(DeviceSample(0)));
        expect_true("C is placed", path.last_job_outcome() == TxJobOutcome::PLACED);
        const Windows w = windows_of(path.front_end());
        assert_true("a well formed sequence", w.well_formed);
        assert_equals("two driver windows", 2, static_cast<int64_t>(w.driver.size()));
        expect_true("the first window holds burst A", w.driver[0].first == 40000 - DRIVER_LEAD && w.driver[0].second == a_end + TAIL);
        expect_true("the second starts exactly when the first ended", w.driver[1].first == w.driver[0].second);
        expect_true("it holds burst C", w.driver[1].first == first_ok - DRIVER_LEAD && w.driver[1].second == first_ok + burst_samples(c) + TAIL);
    });
    it("an ACK of ours that follows our own data burst closer than lead + tail is dropped as busy; a later one is sent: the driver is never switched off inside the ACK", [] {
        Parts p(station());
        TxPath path = make_path(p, PathOptions());
        TxJob a = plain_job(2000, 1, 100, 1);
        const int64_t a_end = 2000 + burst_samples(a);
        expect_true("A pushed", p.jobs.push(a));
        assert_no_error("service A", path.service(DeviceSample(0)));
        AckCandidate c{};
        c.header = header_defaults();
        set_field(c.header.source, "OE3AAA");
        c.header.dest = hash_of("OE3TEC");
        c.header.seq = 9;
        c.header.mode = 6;
        c.header.length = static_cast<uint16_t>(assert_ok("payload_length", payload_length(1200)));
        c.header.crc_ok = true;
        c.payload_demodulated = true;
        c.cw_ok = 0x7;
        c.codeword0_head[0] = 0x80;
        c.sinr_payload_db = c.sinr_pilot_db = c.sinr_header_db = 18.0;
        c.burst_end = DeviceSample(1000);
        AckRequest r{};
        r.candidate = c;
        r.ready = DeviceSample(a_end + 100);   // the ACK would start 100 samples after our burst: inside tail + lead
        expect_true("queued", p.from_rx.push(r));
        assert_no_error("service the ACK", path.service(DeviceSample(a_end)));
        expect_equals("acks_dropped_busy", 1, path.counters().acks_dropped_busy);
        expect_equals("acks_sent", 0, path.counters().acks_sent);
        c.header.seq = 10;
        c.burst_end = DeviceSample(1001);
        r.candidate = c;
        r.ready = DeviceSample(a_end + TAIL + DRIVER_LEAD + 20);
        expect_true("queued again", p.from_rx.push(r));
        assert_no_error("service the second ACK", path.service(DeviceSample(a_end)));
        expect_equals("acks_sent", 1, path.counters().acks_sent);
        const Windows w = windows_of(path.front_end());
        expect_true("a well formed sequence", w.well_formed);
        expect_equals("two driver windows", 2, static_cast<int64_t>(w.driver.size()));
        expect_true("disjoint, in order", w.driver[0].second <= w.driver[1].first);
    });
    it("every burst is marked for the RX stage with its window: [start - the larger lead, end + tail), posted for jobs and for ACKs; mark_own_tx false posts nothing", [] {
        Parts p(station());
        PathOptions o;
        o.pa_fitted = true;
        TxPath path = make_path(p, o);
        TxJob job = plain_job(40000, 1, 100, 1);
        const int64_t n = burst_samples(job);
        expect_true("pushed", p.jobs.push(job));
        assert_no_error("service", path.service(DeviceSample(0)));
        OwnTxMark m{};
        assert_true("a mark", p.links.marks.pop(m));
        expect_equals("from = start - max(driver lead, PA lead)", 40000 - DRIVER_LEAD, m.from.index());
        expect_equals("to = end + tail", 40000 + n + TAIL, m.to.index());
        expect_true("only one", !p.links.marks.pop(m));
        expect_equals("own_marks_posted", 1, path.counters().own_marks_posted);
        Parts q(station());
        PathOptions off;
        off.mark = false;
        TxPath quiet = make_path(q, off);
        expect_true("pushed", q.jobs.push(plain_job(40000, 1, 100, 1)));
        assert_no_error("service", quiet.service(DeviceSample(0)));
        expect_equals("placed", 1, quiet.counters().jobs_built);
        expect_true("no mark", !q.links.marks.pop(m));
    });
    it("a full mark queue refuses the burst (the receiver would hear it): counted, nothing placed, nothing switched; a job behind the read position posts no mark; a ring refusal leaves an unused mark", [] {
        Parts p(station(), 1);
        TxPath path = make_path(p, PathOptions());
        expect_true("A pushed", p.jobs.push(plain_job(40000, 1, 100, 1)));
        assert_no_error("service A", path.service(DeviceSample(0)));
        const int64_t end = p.ring.placed_end().index();
        const int32_t logged = path.front_end().logged();
        expect_true("B pushed", p.jobs.push(plain_job(300000, 2, 100, 2)));
        assert_no_error("service B", path.service(DeviceSample(0)));
        expect_equals("mark_queue_full", 1, path.counters().mark_queue_full);
        expect_true("refused as overlapping", path.last_job_outcome() == TxJobOutcome::OVERLAPS);
        expect_equals("the ring is as before", end, p.ring.placed_end().index());
        expect_equals("the front end is as before", logged, path.front_end().logged());
        Parts q(station());
        TxPath late = make_path(q, PathOptions());
        q.ring.skip_to(DeviceSample(50000));
        expect_true("pushed", q.jobs.push(plain_job(40000, 1, 100, 1)));
        assert_no_error("service", late.service(DeviceSample(50000)));
        expect_true("too late", late.last_job_outcome() == TxJobOutcome::TOO_LATE);
        OwnTxMark m{};
        expect_true("no mark for it", !q.links.marks.pop(m));
        Parts r(station());
        TxPath far = make_path(r, PathOptions());
        expect_true("pushed", r.jobs.push(plain_job(RING - 100, 1, 100, 1)));   // the end is beyond the ring's capacity
        assert_no_error("service", far.service(DeviceSample(0)));
        expect_true("beyond the ring", far.last_job_outcome() == TxJobOutcome::BEYOND_RING);
        expect_equals("the mark was posted and is unused", 1, far.counters().own_marks_unused);
        expect_equals("the front end got nothing", 0, far.front_end().logged());
    });
});

static TestSuite tx_path_exchange_suite("TxPathExchange", [](Tester& it) {
    it("a probe: placed at its start; the ACK that matches ends the exchange ACKED, free at the ACK's end + TA / 2; ONE EXCHANGE_DONE event with the outcome", [] {
        Parts p(station());
        TxPath path = make_path(p, PathOptions());
        TxJob job = exchange_job(10000, 5, 7, true, true, 2);
        assert_no_error("check_job", path.check_job(job));
        expect_true("pushed", p.jobs.push(job));
        assert_no_error("service", path.service(DeviceSample(0)));
        const Buffer<Cf> expected = device_burst(job.header, false, 0, 0, nullptr, 0);
        const int64_t burst_end = 10000 + expected.size();
        expect_true("the exchange runs", path.exchange_active());
        expect_equals("placed_end", burst_end, p.ring.placed_end().index());
        expect_true("no event yet", pop_all(p).empty());
        const int64_t ack_end = burst_end + (TA + 1) / 2 + ACK_SAMPLES;
        expect_true("the ACK is queued", p.links.acks.push(rx_ack(5, 0, ack_end)));
        assert_no_error("service", path.service(DeviceSample(ack_end + 500)));
        const std::vector<Event> events = pop_all(p);
        assert_equals("one event", 1, static_cast<int64_t>(events.size()));
        const ExchangeDoneEvent& x = events[0].exchange;
        expect_true("EXCHANGE_DONE", events[0].kind == EventKind::EXCHANGE_DONE && events[0].producer == Producer::TX_PATH);
        expect_equals("job id", 7, x.job_id);
        expect_true("ACKED", x.status == ExchangeStatus::ACKED && x.cancel == ExchangeCancel::NONE);
        expect_equals("one transmission", 1, x.transmissions);
        expect_equals("sinr code of the ACK", 120, x.sinr_code);
        expect_equals("free_at", ack_end + (TA + 1) / 2, x.free_at.index());
        expect_equals("first start", 10000, x.first_start.index());
        expect_equals("last end", burst_end, x.last_end.index());
        expect_true("the exchange is over", !path.exchange_active());
        expect_equals("counters: started / done", 1, path.counters().exchanges_started);
        expect_equals("done", 1, path.counters().exchanges_done);
        expect_equals("the ACK was taken", 1, path.counters().rx_acks_taken);
    });
    it("a partial ACK: the repeat carries exactly the missing codeword's bytes, at the first sample the front end can be ready; the second ACK ends it ACKED with all three confirmed", [] {
        Parts p(station());
        TxPath path = make_path(p, PathOptions());
        TxJob job = exchange_job(10000, 21, 8, false, true, 3);
        expect_true("pushed", p.jobs.push(job));
        assert_no_error("service", path.service(DeviceSample(0)));
        const int64_t first_end = 10000 + burst_samples(job);
        expect_equals("the whole burst is placed", first_end, p.ring.placed_end().index());
        const int64_t ack_end = first_end + (TA + 1) / 2 + ACK_SAMPLES;
        expect_true("ACK: codewords 0 and 2 received (bits 0 and 1 of the bitmap are the j-th codewords of the transmission)", p.links.acks.push(rx_ack(21, 0x5, ack_end)));
        const int64_t counter = ack_end + 3000;   // the decode lag of the receiver
        assert_no_error("service", path.service(DeviceSample(counter)));
        assert_true("the exchange goes on", path.exchange_active());
        const int64_t start = counter + DRIVER_LEAD;   // later than ack_end + TA / 2: the repeat cannot be placed in the past
        TxJob repeat = job;
        repeat.n_user = 400;
        memcpy(repeat.user, job.user + 400, 400);
        const Buffer<Cf> expected = device_burst(job.header, true, 6, 0, repeat.user, 400);
        expect_equals("placed_end", start + expected.size(), p.ring.placed_end().index());
        Buffer<Cf> out = read_ring(p.ring, start + expected.size());
        expect_true("the repeat is the burst of the missing codeword at the start", same_samples(out, start, expected));
        expect_equals("two transmissions so far", 2, path.counters().exchange_transmissions);
        // the transmission log (task 0097 D.5): where each burst of the exchange is and which codewords it carries
        expect_equals("two records", 2, path.transmissions_logged());
        expect_true("first record: the whole burst", path.transmission(0).start.index() == 10000 && path.transmission(0).end.index() == first_end && path.transmission(0).codeword_mask == 0x7 &&
                                                         path.transmission(0).n_user == 1200 && path.transmission(0).job_id == job.id);
        expect_true("second record: the repeat of codeword 1", path.transmission(1).start.index() == start && path.transmission(1).end.index() == start + expected.size() &&
                                                                   path.transmission(1).codeword_mask == 0x2 && path.transmission(1).n_user == 400);
        expect_true("no event yet", pop_all(p).empty());
        const int64_t ack2_end = start + expected.size() + (TA + 1) / 2 + ACK_SAMPLES;
        expect_true("second ACK", p.links.acks.push(rx_ack(21, 0x1, ack2_end)));
        assert_no_error("service", path.service(DeviceSample(ack2_end + 100)));
        const std::vector<Event> events = pop_all(p);
        const Event* done = find(events, EventKind::EXCHANGE_DONE);
        assert_true("EXCHANGE_DONE", done != nullptr);
        expect_true("ACKED", done->exchange.status == ExchangeStatus::ACKED);
        expect_equals("two transmissions", 2, done->exchange.transmissions);
        expect_equals("every codeword confirmed", 0x7, done->exchange.confirmed_mask);
        expect_equals("free_at", ack2_end + (TA + 1) / 2, done->exchange.free_at.index());
    });
    it("a time-out: the frontier past the bound repeats the burst at the bound, the second time-out ends the exchange GAVE_UP_NO_ACK (retry limit 1); a frontier inside the slot does nothing", [] {
        Parts p(station());
        TxPath path = make_path(p, PathOptions());
        TxJob job = exchange_job(10000, 31, 9, false, true, 1);
        expect_true("pushed", p.jobs.push(job));
        assert_no_error("service", path.service(DeviceSample(0)));
        const int64_t end1 = 10000 + burst_samples(job);
        const int64_t d1 = deadline_of(end1, false, 1200);
        const int64_t ahead = ACK_SAMPLES - ACK_END_TOLERANCE;   // the time-out is detected when frontier + this passes the bound (burst starts: an ACK in time started that early)
        p.links.frontier.publish(DeviceSample(d1 - ahead));
        assert_no_error("service", path.service(DeviceSample(end1 + 100)));
        expect_equals("nothing was repeated at the bound itself", 1, path.counters().exchange_transmissions);
        p.links.frontier.publish(DeviceSample(d1 - ahead + 1));
        assert_no_error("service", path.service(DeviceSample(end1 + 100)));
        expect_equals("the burst was repeated", 2, path.counters().exchange_transmissions);
        const Buffer<Cf> again = device_burst(job.header, true, 6, 0, job.user, 1200);
        Buffer<Cf> out = read_ring(p.ring, d1 + again.size());
        expect_true("all three codewords again, starting at the bound", same_samples(out, d1, again));
        const int64_t end2 = d1 + again.size();
        const int64_t d2 = deadline_of(end2, false, 1200);
        p.links.frontier.publish(DeviceSample(d2 + 1));
        assert_no_error("service", path.service(DeviceSample(end2 + 100)));
        const std::vector<Event> events = pop_all(p);
        const Event* done = find(events, EventKind::EXCHANGE_DONE);
        assert_true("EXCHANGE_DONE", done != nullptr);
        expect_true("GAVE_UP_NO_ACK", done->exchange.status == ExchangeStatus::GAVE_UP_NO_ACK);
        expect_equals("two transmissions", 2, done->exchange.transmissions);
        expect_equals("nothing confirmed", 0, done->exchange.confirmed_mask);
        expect_equals("free_at = the bound of the second", d2, done->exchange.free_at.index());
    });
    it("detection only: with the frontier at the earliest sample that still allows an ACK in time, an ACK that ends exactly at the bound and is decoded later is accepted (ACKED); the repeat is still placed at the bound", [] {
        Parts p(station());
        TxPath path = make_path(p, PathOptions());
        TxJob job = exchange_job(10000, 33, 9, false, true, 2);
        expect_true("pushed", p.jobs.push(job));
        assert_no_error("service", path.service(DeviceSample(0)));
        const int64_t end1 = 10000 + burst_samples(job);
        const int64_t d1 = deadline_of(end1, false, 1200);
        p.links.frontier.publish(DeviceSample(d1 - (ACK_SAMPLES - ACK_END_TOLERANCE)));
        assert_no_error("service", path.service(DeviceSample(d1 - 100)));
        expect_true("still waiting", path.exchange_active() && path.counters().exchange_transmissions == 1);
        expect_true("the ACK, ending at the bound, arrives", p.links.acks.push(rx_ack(33, 0x7, d1)));
        assert_no_error("service", path.service(DeviceSample(d1 + 3000)));
        const std::vector<Event> events = pop_all(p);
        const Event* done = find(events, EventKind::EXCHANGE_DONE);
        assert_true("EXCHANGE_DONE", done != nullptr);
        expect_true("ACKED", done->exchange.status == ExchangeStatus::ACKED);
    });
    it("the order rule: with the frontier past the bound, an ACK that ends exactly at the bound counts (ACKED), one that ends a sample later takes the late path (GAVE_UP_ACK_LATE, late_acks 1)", [] {
        for (int32_t late = 0; late < 2; late++) {
            Parts p(station());
            TxPath path = make_path(p, PathOptions());
            TxJob job = exchange_job(10000, 41, 11, false, true, 0);
            expect_true("pushed", p.jobs.push(job));
            assert_no_error("service", path.service(DeviceSample(0)));
            const int64_t end1 = 10000 + burst_samples(job);
            const int64_t d1 = deadline_of(end1, false, 1200);
            expect_true("ACK queued", p.links.acks.push(rx_ack(41, 0x7, d1 + late)));
            p.links.frontier.publish(DeviceSample(d1 + 50000));   // the frontier is already past the bound when the TX path looks
            assert_no_error("service", path.service(DeviceSample(d1 + 60000)));
            const std::vector<Event> events = pop_all(p);
            const Event* done = find(events, EventKind::EXCHANGE_DONE);
            assert_true("EXCHANGE_DONE", done != nullptr);
            if (late == 0) {
                expect_true("ACKED at the bound", done->exchange.status == ExchangeStatus::ACKED);
                expect_equals("no late ACK", 0, done->exchange.late_acks);
            } else {
                expect_true("late: GAVE_UP_ACK_LATE", done->exchange.status == ExchangeStatus::GAVE_UP_ACK_LATE);
                expect_equals("late_acks", 1, done->exchange.late_acks);
            }
        }
    });
    it("no ACK requested: one transmission, EXCHANGE_DONE SENT at once, free at the burst's end + TA / 2", [] {
        Parts p(station());
        TxPath path = make_path(p, PathOptions());
        TxJob job = exchange_job(10000, 51, 12, false, false, 0);
        expect_true("pushed", p.jobs.push(job));
        assert_no_error("service", path.service(DeviceSample(0)));
        const int64_t end1 = 10000 + burst_samples(job);
        const std::vector<Event> events = pop_all(p);
        const Event* done = find(events, EventKind::EXCHANGE_DONE);
        assert_true("EXCHANGE_DONE", done != nullptr);
        expect_true("SENT", done->exchange.status == ExchangeStatus::SENT);
        expect_equals("one transmission", 1, done->exchange.transmissions);
        expect_equals("free_at", end1 + (TA + 1) / 2, done->exchange.free_at.index());
        expect_true("idle", !path.exchange_active());
    });
    it("one exchange at a time: while an exchange runs the next job (and the plain job behind it) stays in the job queue; they go out, in order, when it is over", [] {
        Parts p(station());
        TxPath path = make_path(p, PathOptions());
        TxJob e1 = exchange_job(10000, 61, 1, false, true, 0);
        TxJob e2 = exchange_job(300000, 62, 2, false, true, 0);
        TxJob plain = plain_job(500000, 63, 20, 3);
        expect_true("E1", p.jobs.push(e1));
        expect_true("E2", p.jobs.push(e2));
        expect_true("plain", p.jobs.push(plain));
        assert_no_error("service", path.service(DeviceSample(0)));
        expect_equals("the two others wait", 2, p.jobs.size());
        expect_equals("E1 is placed", 1, path.counters().exchange_transmissions);
        const int64_t end1 = 10000 + burst_samples(e1);
        expect_true("E1's ACK", p.links.acks.push(rx_ack(61, 0x7, end1 + (TA + 1) / 2 + ACK_SAMPLES)));
        assert_no_error("service", path.service(DeviceSample(end1 + 12000)));
        expect_equals("E2 is placed, the plain job still waits behind it", 1, p.jobs.size());
        expect_equals("E2 started", 2, path.counters().exchanges_started);
        expect_equals("no plain job built yet", 0, path.counters().jobs_built);
        const int64_t end2 = 300000 + burst_samples(e2);
        expect_true("E2's ACK", p.links.acks.push(rx_ack(62, 0x7, end2 + (TA + 1) / 2 + ACK_SAMPLES)));
        assert_no_error("service", path.service(DeviceSample(end2 + 12000)));
        expect_equals("the queue is empty", 0, p.jobs.size());
        expect_equals("the plain job was built", 1, path.counters().jobs_built);
        expect_equals("two EXCHANGE_DONE events", 2, static_cast<int64_t>(pop_all(p).size()));
    });
    it("the probe and the data burst after it: the data job starts at the probe's free_at without waiting for anything else; a failed, unknown or too late predecessor cancels it (CANCELLED, no transmission)", [] {
        const int64_t probe_start = 10000;
        auto run = [&](bool probe_acked, int64_t after_id, int64_t late_counter, ExchangeCancel& cancel, int64_t& start_out, int32_t& transmissions, int64_t& free_at) {
            Parts p(station());
            TxPath path = make_path(p, PathOptions());
            TxJob probe = exchange_job(probe_start, 71, 10, true, true, 0);
            TxJob data = exchange_job(0, 72, 11, false, true, 0);
            data.after_id = after_id;
            data.max_lateness = DeviceSampleCount(5000);
            expect_true("probe", p.jobs.push(probe));
            expect_true("data", p.jobs.push(data));
            assert_no_error("service", path.service(DeviceSample(0)));
            expect_equals("the data job waits", 1, p.jobs.size());
            const int64_t pend = probe_start + burst_samples(probe);
            const int64_t ack_end = pend + (TA + 1) / 2 + ACK_SAMPLES;
            int64_t counter;
            if (probe_acked) {
                expect_true("ACK", p.links.acks.push(rx_ack(71, 0, ack_end)));
                counter = late_counter > 0 ? late_counter : ack_end + 1000;
            } else {
                const int64_t d = deadline_of(pend, true, 0);
                p.links.frontier.publish(DeviceSample(d + 1));
                counter = pend + 100;
            }
            assert_no_error("service", path.service(DeviceSample(counter)));
            const std::vector<Event> events = pop_all(p);
            const Event* probe_done = find(events, EventKind::EXCHANGE_DONE, 0);
            assert_true("the probe's event", probe_done != nullptr && probe_done->exchange.job_id == 10);
            free_at = probe_done->exchange.free_at.index();
            const Event* data_done = find(events, EventKind::EXCHANGE_DONE, 1);
            cancel = ExchangeCancel::NONE;
            transmissions = 0;
            start_out = -1;
            if (data_done != nullptr) {   // cancelled at once
                assert_true("the data job's event", data_done->exchange.job_id == 11);
                cancel = data_done->exchange.cancel;
                transmissions = data_done->exchange.transmissions;
            } else {
                assert_true("the data exchange runs", path.exchange_active());
                start_out = p.ring.placed_end().index() - burst_samples(data);
                transmissions = path.counters().exchange_transmissions;
            }
        };
        ExchangeCancel cancel;
        int64_t start, free_at;
        int32_t transmissions;
        run(true, 10, 0, cancel, start, transmissions, free_at);
        expect_true("not cancelled", cancel == ExchangeCancel::NONE);
        expect_equals("the data burst starts at the probe's free_at", free_at, start);
        expect_equals("probe + data = two transmissions", 2, transmissions);
        run(false, 10, 0, cancel, start, transmissions, free_at);
        expect_true("the probe was lost: CHAIN_PREDECESSOR", cancel == ExchangeCancel::CHAIN_PREDECESSOR);
        expect_equals("no transmission", 0, transmissions);
        run(true, 99, 0, cancel, start, transmissions, free_at);
        expect_true("another predecessor named: CHAIN_PREDECESSOR", cancel == ExchangeCancel::CHAIN_PREDECESSOR);
        run(true, 10, 400000, cancel, start, transmissions, free_at);
        expect_true("the start would be later than free_at + max_lateness: CHAIN_LATE", cancel == ExchangeCancel::CHAIN_LATE);
        expect_equals("no data transmission", 0, transmissions);
    });
    it("refusals: no links, a codeword sum that is not n_user, a job behind the read position: each is an error to the caller (check_job) or an ERROR event with the job id and an EXCHANGE_DONE (CANCELLED, JOB_REFUSED / PLACEMENT_REFUSED)", [] {
        {
            Parts p(station());
            PathOptions o;
            o.links = false;
            TxPath path = make_path(p, o);
            const ErrorOr<void> r = path.check_job(exchange_job(10000, 1, 1, false, true, 0));
            expect_true("an exchange job without links: CALL_ORDER", r.is_error() && r.error().code() == ErrorCode::CALL_ORDER);
            expect_true("a plain job is fine", !path.check_job(plain_job(10000, 1, 100, 1)).is_error());
        }
        {
            Parts p(station());
            TxPath path = make_path(p, PathOptions());
            TxJob bad = exchange_job(10000, 2, 2, false, true, 0);
            bad.ex.codeword_bytes[2] = 300;
            const ErrorOr<void> r = path.check_job(bad);
            expect_true("sizes that do not add up", r.is_error() && r.error().code() == ErrorCode::SIZE_OUT_OF_RANGE);
            TxJob bc = exchange_job(10000, 2, 2, true, true, 0);
            bc.ex.n_codewords = 1;
            expect_true("a probe with a codeword", path.check_job(bc).is_error());
            expect_true("pushed anyway", p.jobs.push(bad));
            assert_no_error("service", path.service(DeviceSample(0)));
            const std::vector<Event> events = pop_all(p);
            const Event* err = find(events, EventKind::ERROR);
            const Event* done = find(events, EventKind::EXCHANGE_DONE);
            assert_true("an ERROR event", err != nullptr);
            expect_equals("it names the job", 2, err->error.value);
            assert_true("an EXCHANGE_DONE", done != nullptr);
            expect_true("CANCELLED, JOB_REFUSED", done->exchange.status == ExchangeStatus::CANCELLED && done->exchange.cancel == ExchangeCancel::JOB_REFUSED);
            expect_equals("nothing placed", 0, p.ring.placed_end().index());
            expect_true("idle", !path.exchange_active());
        }
        {
            Parts p(station());
            TxPath path = make_path(p, PathOptions());
            p.ring.skip_to(DeviceSample(50000));
            expect_true("pushed", p.jobs.push(exchange_job(1000, 3, 3, false, true, 0)));
            assert_no_error("service", path.service(DeviceSample(50000)));
            const std::vector<Event> events = pop_all(p);
            const Event* err = find(events, EventKind::ERROR);
            const Event* done = find(events, EventKind::EXCHANGE_DONE);
            assert_true("an ERROR event", err != nullptr && err->error.value == 3);
            assert_true("an EXCHANGE_DONE", done != nullptr);
            expect_true("CANCELLED, PLACEMENT_REFUSED", done->exchange.status == ExchangeStatus::CANCELLED && done->exchange.cancel == ExchangeCancel::PLACEMENT_REFUSED);
            expect_equals("no transmission", 0, done->exchange.transmissions);
            expect_true("idle again", !path.exchange_active());
        }
    });
    it("shutdown with an exchange running: EXCHANGE_DONE (CANCELLED, SHUTDOWN) and the front end's safe state", [] {
        Parts p(station());
        PathOptions o;
        o.pa_fitted = true;
        TxPath path = make_path(p, o);
        expect_true("pushed", p.jobs.push(exchange_job(10000, 81, 13, false, true, 3)));
        assert_no_error("service", path.service(DeviceSample(0)));
        assert_true("running", path.exchange_active());
        path.switch_off(DeviceSample(20000));
        const std::vector<Event> events = pop_all(p);
        const Event* done = find(events, EventKind::EXCHANGE_DONE);
        assert_true("EXCHANGE_DONE", done != nullptr);
        expect_true("CANCELLED, SHUTDOWN", done->exchange.status == ExchangeStatus::CANCELLED && done->exchange.cancel == ExchangeCancel::SHUTDOWN);
        expect_equals("one transmission was placed", 1, done->exchange.transmissions);
        expect_true("not active", !path.exchange_active());
        const FrontEnd& f = path.front_end();
        expect_true("the last two actions are PA_OFF and TX_DRIVER_OFF at the stop", f.record(f.logged() - 2).action == FrontEndAction::PA_OFF && f.record(f.logged() - 1).action == FrontEndAction::TX_DRIVER_OFF &&
                                                                                      f.record(f.logged() - 1).due.index() == 20000);
    });
    it("ACKs that are not ours: with no exchange waiting they are counted unmatched; during an exchange an ACK of another sequence number or another station changes nothing", [] {
        Parts p(station());
        TxPath path = make_path(p, PathOptions());
        expect_true("an ACK with no exchange", p.links.acks.push(rx_ack(1, 0x7, 5000)));
        assert_no_error("service", path.service(DeviceSample(6000)));
        expect_equals("taken", 1, path.counters().rx_acks_taken);
        expect_equals("unmatched", 1, path.counters().rx_acks_unmatched);
        TxJob job = exchange_job(10000, 91, 14, false, true, 0);
        expect_true("pushed", p.jobs.push(job));
        assert_no_error("service", path.service(DeviceSample(7000)));
        const int64_t end1 = 10000 + burst_samples(job);
        expect_true("another sequence number", p.links.acks.push(rx_ack(92, 0x7, end1 + 9000)));
        expect_true("another station", p.links.acks.push(rx_ack(91, 0x7, end1 + 9000, "OE3ZZZ")));
        assert_no_error("service", path.service(DeviceSample(end1 + 9500)));
        expect_true("the exchange goes on", path.exchange_active());
        expect_equals("both ignored", 2, path.exchange_sender().ignored_acks());
        expect_true("no event", pop_all(p).empty());
    });
});
