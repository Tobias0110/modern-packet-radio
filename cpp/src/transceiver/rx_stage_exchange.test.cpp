// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// RxStage, task 0097 D.2 / D.3 (with the real chain): an ACK burst in the stream is posted to the TX path's queue with its header and its end; the frontier never
// passes an ACK that is not delivered (checked after every block) and never the counter; an own transmission (a mark) makes the stage deaf: no edge in it is made a
// candidate (stats edges_own), no event, no ACK; a foreign burst that starts before the mark and overlaps it is decoded as usual; a mark of a noise-only interval changes no
// event of a later burst; late and overflowing marks are counted.
#include <complex>
#include <cstdio>
#include <vector>

#include "base/closed_types.h"
#include "base/error_or.h"
#include "base/seqlock_cell.h"
#include "rx_stage_stream.h"
#include "test_framework.h"
#include "transceiver/event_queue.h"
#include "transceiver/exchange_links.h"
#include "transceiver/own_tx_mark.h"
#include "transceiver/received_ack.h"
#include "transceiver/rx_stage.h"

using namespace modem;
using namespace test_framework;
using namespace rx_stage_test;

namespace {

constexpr int32_t RATE = 150000;
const BurstSpec ack_spec = {TYPE_ACK, false, 0, 0, 0, 31};
const BurstSpec data_spec = {TYPE_DATA, true, 10, 0, 40, 32};

struct PostedMark {
    int64_t before_block;
    OwnTxMark mark;
};

struct Run {
    std::vector<Event> bursts;               // BURST_RECEIVED events
    std::vector<ReceivedAck> acks;
    RxStats stats;
    int64_t last_frontier = 0;
    int64_t counter = 0;
    bool frontier_ok = true;                 // monotone, never past the counter
    bool ack_before_frontier = true;         // an ACK that ended before the frontier was already queued
    int64_t max_lag = 0;                     // counter - frontier, the largest after the first second
};

// Runs the stream through a stage with the links; `true_end` = the device sample after the first burst (an ACK burst), -1 for none.
Run run(const TestStream& st, const std::vector<PostedMark>& marks, int64_t true_end, bool links = true, bool dc_exclude = true) {
    EventQueue events = assert_ok("events", EventQueue::create(EventQueueConfig{64, 256}));
    AckRequestQueue acks = assert_ok("acks", AckRequestQueue::create(16));
    ExchangeLinks l(assert_ok("received", ReceivedAckQueue::create(16)), assert_ok("marks", OwnTxMarkQueue::create(16)));
    RxConfig rc = default_run(RATE).rx;
    rc.own_tx_dc_exclude = dc_exclude;
    RxStage stage = assert_ok("stage", RxStage::create(rc, Nullable<DecodeQueue>(), NonNull<EventQueue>(events), NonNull<AckRequestQueue>(acks)));
    if (links)
        stage.set_exchange_links(NonNull<ReceivedAckQueue>(l.acks), NonNull<OwnTxMarkQueue>(l.marks), NonNull<SeqlockCell<DeviceSample>>(l.frontier));
    Run out;
    const int32_t block = RX_BLOCK_DEFAULT;
    for (int64_t k = 0; (k + 1) * block <= st.n; k++) {
        for (const PostedMark& m : marks)
            if (m.before_block == k)
                expect_true("mark queued", l.marks.push(m.mark));
        assert_ok("process_block", stage.process_block(Span<const Cf>(st.samples.data() + k * block, block), DeviceSample((k + 1) * block)));
        Event e;
        while (events.pop(Producer::RX_STAGE, e))
            if (e.kind == EventKind::BURST_RECEIVED) {
                out.bursts.push_back(e);
                if (e.burst.slot >= 0)
                    stage.result_slots().release(e.burst.slot);
            }
        ReceivedAck a;
        while (l.acks.pop(a))
            out.acks.push_back(a);
        const int64_t frontier = l.frontier.read().value.index();
        const int64_t counter = (k + 1) * block;
        if (frontier < out.last_frontier || frontier > counter)
            out.frontier_ok = false;
        out.last_frontier = frontier;
        if (true_end >= 0 && frontier > true_end + 4 && out.acks.empty())
            out.ack_before_frontier = false;
        if (counter > RATE && counter - frontier > out.max_lag)
            out.max_lag = counter - frontier;
    }
    out.stats = stage.stats();
    out.counter = st.n;
    return out;
}

int64_t n_device(const BurstSpec& sp) {
    BurstBuilder builder = assert_ok("builder", BurstBuilder::create(MAX_USER_BYTES, KAISER_BETA));
    TxRateAdapter rs = assert_ok("tx adapter", TxRateAdapter::create(RATE));
    return rs.output_length(assert_ok("length", builder.burst_length(sp.has_payload, sp.mode, sp.rate, sp.has_payload ? sp.n_user : 1)));
}

int32_t decoded(const Run& r) {
    int32_t n = 0;
    for (const Event& e : r.bursts)
        n += e.burst.status == DemodStatus::PAYLOAD_DECODED || e.burst.status == DemodStatus::HEADER_ONLY ? 1 : 0;
    return n;
}

}  // namespace

static TestSuite rx_stage_exchange_suite("RxStageExchange", [](Tester& it) {
    it("an ACK burst is posted with its header and its end (the sample after it); a data burst is not; the frontier is monotone, never past the counter and never past an undelivered ACK", [] {
        const BurstSpec specs[2] = {ack_spec, data_spec};
        const TestStream st = make_stream(RATE, specs, 2, 150000, 100000, 300000, 0.01f, 5);
        const int64_t end = st.at[0] + n_device(ack_spec);
        const Run r = run(st, {}, end);
        assert_equals("one ACK posted", 1, static_cast<int64_t>(r.acks.size()));
        expect_true("type ACK, good CRC", r.acks[0].header.type == TYPE_ACK && r.acks[0].header.crc_ok);
        expect_equals("sequence", 31, r.acks[0].header.seq);
        printf("      ACK end %lld, the end of the burst's samples in the stream %lld (%lld samples earlier: the adapters' tails)\n", static_cast<long long>(r.acks[0].end.index()),
               static_cast<long long>(end), static_cast<long long>(end - r.acks[0].end.index()));
        expect_true("its end is the end of the burst in the stream within 250 samples (1.7 ms: the tails of the TX and RX adapters)", std::abs(r.acks[0].end.index() - end) <= 250);
        expect_equals("both bursts reported", 2, decoded(r));
        expect_equals("posted counter", 1, r.stats.received_acks_posted);
        expect_true("the frontier is monotone and never past the counter", r.frontier_ok);
        expect_true("no frontier past the ACK before the ACK was queued", r.ack_before_frontier);
        expect_true("the frontier ends past the ACK", r.last_frontier > end);
        printf("      (detection lag: the frontier is at most %.1f ms behind the counter; at 150 kS/s)\n", 1000.0 * static_cast<double>(r.max_lag) / RATE);
    });
    it("without links the stage posts nothing and publishes nothing", [] {
        const TestStream st = make_stream(RATE, &ack_spec, 1, 150000, 100000, 200000, 0.01f, 5);
        const Run r = run(st, {}, -1, false);
        expect_equals("no ACK", 0, static_cast<int64_t>(r.acks.size()));
        expect_equals("the burst is reported as before", 1, decoded(r));
        expect_equals("no frontier", 0, r.last_frontier);
    });
    it("an own transmission over an ACK-like burst: no edge becomes a candidate, no event, no ACK (edges_own counted); the same stream without the mark is heard", [] {
        const TestStream st = make_stream(RATE, &ack_spec, 1, 150000, 100000, 250000, 0.01f, 7);
        const int64_t a = st.at[0], b = a + n_device(ack_spec);
        const Run heard = run(st, {}, -1);
        expect_equals("heard without a mark", 1, decoded(heard));
        const std::vector<PostedMark> mark = {{0, OwnTxMark{DeviceSample(a - 300), DeviceSample(b + 50)}}};
        const Run deaf = run(st, mark, -1);
        expect_equals("no event", 0, static_cast<int64_t>(deaf.bursts.size()));
        expect_equals("no ACK", 0, static_cast<int64_t>(deaf.acks.size()));
        expect_equals("no candidate", 0, deaf.stats.candidates);
        expect_true("the edge was skipped and counted", deaf.stats.edges_own >= 1);
        expect_equals("one mark taken", 1, deaf.stats.own_marks);
        expect_equals("not late", 0, deaf.stats.own_marks_late);
    });
    it("a foreign burst that starts before the mark and overlaps it is decoded as usual (the samples are not changed); one that starts inside the mark is not heard; a burst after the mark is", [] {
        const BurstSpec specs[3] = {{TYPE_DATA, true, 10, 0, 40, 41}, {TYPE_DATA, true, 10, 0, 40, 42}, {TYPE_DATA, true, 10, 0, 40, 43}};
        const TestStream st = make_stream(RATE, specs, 3, 150000, 150000, 300000, 0.01f, 3);
        const int64_t n = n_device(specs[0]);
        // the mark covers the second half of burst 41, the whole of burst 42 (its start is inside) and nothing of burst 43
        const std::vector<PostedMark> mark = {{0, OwnTxMark{DeviceSample(st.at[0] + n / 2), DeviceSample(st.at[1] + n + 100)}}};
        const Run r = run(st, mark, -1);
        std::vector<uint16_t> seqs;
        for (const Event& e : r.bursts)
            if (e.burst.header_ok && e.burst.status == DemodStatus::PAYLOAD_DECODED)
                seqs.push_back(e.burst.header.seq);
        expect_equals("two bursts decoded", 2, static_cast<int64_t>(seqs.size()));
        expect_true("41 (started before the mark) and 43 (after it)", seqs.size() == 2 && seqs[0] == 41 && seqs[1] == 43);
        expect_true("42 (started inside) was not heard: an edge skipped", r.stats.edges_own >= 1);
    });
    it("a mark over noise only: without the DC exclusion a later burst gives the same decisions and positions with and without marks (with or without the DC exclusion); only the SINR / CFO digits differ, by less than 0.05 dB / 0.01 Hz", [] {
        const TestStream st = make_stream(RATE, &data_spec, 1, 450000, 100000, 300000, 0.01f, 9);
        const std::vector<PostedMark> mark = {{0, OwnTxMark{DeviceSample(100000), DeviceSample(130000)}}, {0, OwnTxMark{DeviceSample(200000), DeviceSample(260000)}}};
        const Run a = run(st, {}, -1), plain = run(st, mark, -1, true, false), dc = run(st, mark, -1, true, true);
        assert_equals("the same number of events (no DC exclusion)", a.bursts.size(), plain.bursts.size());
        assert_equals("the same number of events (DC exclusion)", a.bursts.size(), dc.bursts.size());
        for (size_t i = 0; i < a.bursts.size(); i++) {
            const BurstReceivedEvent& x = a.bursts[i].burst;
            const BurstReceivedEvent& y = plain.bursts[i].burst;
            const BurstReceivedEvent& z = dc.bursts[i].burst;
            expect_true("event " + std::to_string(i) + " without the DC exclusion: the same decisions and positions, the estimates within a hair (a skipped noise edge no longer excludes its DC chunk)",
                        x.status == y.status && x.header.seq == y.header.seq && x.cw_ok == y.cw_ok && x.start.index() == y.start.index() && x.end.index() == y.end.index() && x.done.index() == y.done.index() &&
                        std::abs(x.sinr_pay_db - y.sinr_pay_db) < 0.05 && std::abs(x.cfo_hz - y.cfo_hz) < 0.01);
            expect_true("event " + std::to_string(i) + " with the DC exclusion: the same decisions and positions, the estimates within a hair", x.status == z.status && x.header.seq == z.header.seq &&
                                                                                                                                       x.cw_ok == z.cw_ok && x.start.index() == z.start.index() && x.end.index() == z.end.index() &&
                                                                                                                                       std::abs(x.sinr_pay_db - z.sinr_pay_db) < 0.05 && std::abs(x.sinr_hdr_db - z.sinr_hdr_db) < 0.05 &&
                                                                                                                                       std::abs(x.cfo_hz - z.cfo_hz) < 0.01);
        }
        expect_equals("the burst decoded", 1, decoded(plain));
    });
    it("a mark that starts behind samples already processed is counted late; more than eight pending marks drop the oldest and count it", [] {
        const TestStream st = make_stream(RATE, &data_spec, 1, 150000, 100000, 100000, 0.01f, 11);
        const std::vector<PostedMark> late = {{20, OwnTxMark{DeviceSample(1000), DeviceSample(5000)}}};
        const Run r = run(st, late, -1);
        expect_equals("one mark", 1, r.stats.own_marks);
        expect_equals("late", 1, r.stats.own_marks_late);
        std::vector<PostedMark> many;
        for (int64_t i = 0; i < 9; i++)
            many.push_back({0, OwnTxMark{DeviceSample(400000 + i * 10000), DeviceSample(405000 + i * 10000)}});
        const Run m = run(st, many, -1);
        expect_equals("nine marks taken", 9, m.stats.own_marks);
        expect_equals("one dropped", 1, m.stats.own_marks_overflow);
    });
});
