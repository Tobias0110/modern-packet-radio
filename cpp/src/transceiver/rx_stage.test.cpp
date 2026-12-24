// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// RxStage (task 0096 A.1; the tests of the chain moved from cpp/tests/modem_server.test.cpp's world): a synthetic device-rate stream (noise plus a header-only data
// burst, a small data burst, a large data burst; BurstBuilder + TxRateAdapter) through the stage in the single-thread mode (worker_decode false) and in the
// product mode (worker_decode true, a DecodeQueue, a DecodeWorker serviced after every block): the events and the ACK requests are IDENTICAL (status,
// header, codeword mask, start, end, done, user bytes, the SINRs bit for bit); compaction does not change them; a full ACK request queue and a full result
// slot pool are counted, never waited for; an ACK burst posts no ACK candidate; the configuration is checked.
#include "transceiver/rx_stage.h"

#include <algorithm>
#include <cmath>
#include <cstring>
#include <vector>

#include "rx_stage_stream.h"
#include "test_framework.h"
#include "transceiver/ack_request_queue.h"
#include "transceiver/decode_queue.h"
#include "transceiver/event_queue.h"

using namespace modem;
using namespace test_framework;
using namespace rx_stage_test;

namespace {

constexpr int32_t RATE = 150000;

// header-only data burst, a small data burst (one the probe instance decodes whole), a large one (through the DecodeQueue)
const BurstSpec BURSTS[3] = {
    {TYPE_DATA, false, 0, 0, 0, 11},
    {TYPE_DATA, true, 10, 0, 40, 12},
    {TYPE_DATA, true, 6, 0, 1500, 13},
};

TestStream three_bursts() { return make_stream(RATE, BURSTS, 3, 150000, 100000, 200000, 0.01f, 7); }

bool same_bits(double a, double b) { return memcmp(&a, &b, sizeof a) == 0; }

bool same_header(const Header& a, const Header& b) {
    return a.type == b.type && a.version == b.version && memcmp(a.source.bytes, b.source.bytes, CALLSIGN_FIELD_LEN) == 0 && a.dest == b.dest && a.seq == b.seq && a.mode == b.mode &&
           a.rate == b.rate && a.length == b.length && a.ack == b.ack && a.sinr == b.sinr && a.src_ssid == b.src_ssid && a.crc_ok == b.crc_ok;
}

bool same_event(const Collected& a, const Collected& b) {
    const BurstReceivedEvent& x = a.burst;
    const BurstReceivedEvent& y = b.burst;
    return x.status == y.status && x.header_ok == y.header_ok && same_header(x.header, y.header) && x.n_codewords == y.n_codewords && x.cw_ok == y.cw_ok && x.start == y.start && x.end == y.end &&
           x.done == y.done && same_bits(x.sinr_pay_db, y.sinr_pay_db) && same_bits(x.sinr_hdr_db, y.sinr_hdr_db) && same_bits(x.sinr_pilot_db, y.sinr_pilot_db) && same_bits(x.cfo_hz, y.cfo_hz) &&
           same_bits(x.sfo_ppm, y.sfo_ppm) && x.n_erased == y.n_erased && x.n_user == y.n_user && a.user == b.user;
}

bool same_request(const AckRequest& a, const AckRequest& b) {
    const AckCandidate& x = a.candidate;
    const AckCandidate& y = b.candidate;
    return same_header(x.header, y.header) && x.payload_demodulated == y.payload_demodulated && x.cw_ok == y.cw_ok && memcmp(x.codeword0_head, y.codeword0_head, OFFSET_BYTES) == 0 &&
           same_bits(x.sinr_payload_db, y.sinr_payload_db) && same_bits(x.sinr_pilot_db, y.sinr_pilot_db) && same_bits(x.sinr_header_db, y.sinr_header_db) && x.burst_end == y.burst_end &&
           a.ready == b.ready;
}

// the events sorted by burst start (the two modes post in a different order within a block)
std::vector<Collected> by_start(std::vector<Collected> v) {
    for (size_t i = 1; i < v.size(); i++)
        for (size_t j = i; j > 0 && v[j].burst.start < v[j - 1].burst.start; j--)
            std::swap(v[j], v[j - 1]);
    return v;
}

std::vector<AckRequest> acks_by_end(std::vector<AckRequest> v) {
    for (size_t i = 1; i < v.size(); i++)
        for (size_t j = i; j > 0 && v[j].candidate.burst_end < v[j - 1].candidate.burst_end; j--)
            std::swap(v[j], v[j - 1]);
    return v;
}

}  // namespace

static TestSuite rx_stage_suite("RxStage", [](Tester& it) {
    it("the configuration is checked: block, scan period, worker mode without a decode queue", [] {
        EventQueue events = assert_ok("events", EventQueue::create(EventQueueConfig{8, 8}));
        AckRequestQueue acks = assert_ok("acks", AckRequestQueue::create(4));
        RxConfig rc;
        rc.device_rate = RATE;
        rc.block = 10;
        expect_error("block 10", ErrorCode::ARGUMENT_OUT_OF_RANGE, RxStage::create(rc, Nullable<DecodeQueue>(), NonNull<EventQueue>(events), NonNull<AckRequestQueue>(acks)));
        rc.block = RX_BLOCK_DEFAULT;
        rc.scan_ms = 0.5;
        expect_error("scan 0.5 ms", ErrorCode::ARGUMENT_OUT_OF_RANGE, RxStage::create(rc, Nullable<DecodeQueue>(), NonNull<EventQueue>(events), NonNull<AckRequestQueue>(acks)));
        rc.scan_ms = RX_SCAN_MS_DEFAULT;
        rc.worker_decode = true;
        expect_error("worker mode needs the queue", ErrorCode::CALL_ORDER, RxStage::create(rc, Nullable<DecodeQueue>(), NonNull<EventQueue>(events), NonNull<AckRequestQueue>(acks)));
        rc.worker_decode = false;
        rc.device_rate = 12345;
        expect_true("an unsupported device rate is refused", RxStage::create(rc, Nullable<DecodeQueue>(), NonNull<EventQueue>(events), NonNull<AckRequestQueue>(acks)).is_error());
    });
    it("the defaults are the project's: block 1024, scan 10 ms, gate B, DC removal and V3b as the library's switches", [] {
        RxConfig rc;
        expect_equals("block", 1024, rc.block);
        expect_equals("scan", 10.0, rc.scan_ms);
        expect_true("gate B", rc.gate == IdleGateKind::B);
        expect_true("V3b default", rc.v3b == RX_EQ_V3B_DEFAULT);
        expect_true("DC stage default", rc.dc_remove == RX_DC_REMOVE_DEFAULT);
        expect_true("DC fit default", rc.dc_fit == RX_DC_FIT_DEFAULT);
        expect_true("single-thread decode unless asked", !rc.worker_decode);
    });
    it("single-thread mode: three bursts give three events with the sent headers and user bytes, and one ACK request each with a valid data header", [] {
        const TestStream st = three_bursts();
        const RunResult r = run_stream(st, default_run(RATE));
        assert_equals("three events", 3u, r.bursts.size());
        const std::vector<Collected> ev = by_start(r.bursts);
        expect_true("header-only burst", ev[0].burst.status == DemodStatus::HEADER_ONLY && ev[0].burst.header_ok && ev[0].burst.header.seq == 11 && ev[0].burst.n_user == 0 && ev[0].burst.slot == -1);
        expect_true("small burst decoded", ev[1].burst.status == DemodStatus::PAYLOAD_DECODED && ev[1].burst.header.seq == 12 && ev[1].burst.n_user == 40);
        expect_true("small burst's user bytes", ev[1].user == user_pattern(12, 40));
        expect_true("large burst decoded", ev[2].burst.status == DemodStatus::PAYLOAD_DECODED && ev[2].burst.header.seq == 13 && ev[2].burst.n_user == 1500);
        expect_true("large burst's user bytes", ev[2].user == user_pattern(13, 1500));
        for (const Collected& c : ev) {
            expect_true("produced by the stage", c.from == Producer::RX_STAGE);
            expect_true("burst end known and after the start", c.burst.end > c.burst.start);
            expect_true("done is the end of a block: a multiple of the block size", c.burst.done.index() % RX_BLOCK_DEFAULT == 0);
        }
        expect_equals("all codewords of the large burst correct", static_cast<uint16_t>((1u << ev[2].burst.n_codewords) - 1u), ev[2].burst.cw_ok);
        assert_equals("three ACK requests", 3u, r.rx_acks.size());
        const std::vector<AckRequest> acks = acks_by_end(r.rx_acks);
        expect_true("burst 1: header-only: payload not demodulated", acks[0].candidate.header.seq == 11 && !acks[0].candidate.payload_demodulated && acks[0].candidate.cw_ok == 0);
        expect_true("burst 3: payload demodulated, mask = the event's", acks[2].candidate.header.seq == 13 && acks[2].candidate.payload_demodulated && acks[2].candidate.cw_ok == ev[2].burst.cw_ok);
        expect_true("burst 3: codeword 0's first bytes", memcmp(acks[2].candidate.codeword0_head, user_pattern(13, 1500).data(), OFFSET_BYTES) == 0);
        expect_true("burst 2: SINR measured", std::isfinite(acks[1].candidate.sinr_payload_db) || std::isfinite(acks[1].candidate.sinr_pilot_db));
        for (size_t i = 0; i < 3; i++) {
            expect_true("the ACK request's burst end is the device position of the event's end",
                        acks[i].candidate.burst_end.index() > 0 && acks[i].candidate.burst_end.index() <= ev[i].burst.done.index());
            expect_true("ready = done of its event", acks[i].ready == ev[i].burst.done);
        }
        expect_equals("no ACK request refused", 0, r.stats.ack_requests_dropped);
        expect_equals("every result slot was released: none missing", 0, r.stats.result_slots_full);
        expect_equals("no pending candidate at the end", 0, r.n_pending);
    });
    it("worker mode (probe instance + DecodeQueue + DecodeWorker) gives events and ACK requests IDENTICAL to the single-thread mode, bit for bit", [] {
        const TestStream st = three_bursts();
        const RunResult single = run_stream(st, default_run(RATE));
        RunConfig wc = default_run(RATE);
        wc.use_worker = true;
        const RunResult worker = run_stream(st, wc);
        assert_equals("three events in single-thread mode", 3u, single.bursts.size());
        assert_equals("three events in worker mode", 3u, worker.bursts.size());
        const std::vector<Collected> a = by_start(single.bursts), b = by_start(worker.bursts);
        for (size_t i = 0; i < 3; i++)
            expect_true("event " + std::to_string(i) + " is identical", same_event(a[i], b[i]));
        assert_equals("ACK requests: the stage's and the worker's together", 3u, worker.rx_acks.size() + worker.worker_acks.size());
        std::vector<AckRequest> both = worker.rx_acks;
        both.insert(both.end(), worker.worker_acks.begin(), worker.worker_acks.end());
        const std::vector<AckRequest> x = acks_by_end(single.rx_acks), y = acks_by_end(both);
        for (size_t i = 0; i < 3; i++)
            expect_true("ACK request " + std::to_string(i) + " is identical", same_request(x[i], y[i]));
        // who decoded what: the stage decoded the header-only burst and the small one (probe instance), the worker the large one
        expect_equals("the stage's events", 2u, static_cast<size_t>(std::count_if(worker.bursts.begin(), worker.bursts.end(), [](const Collected& c) { return c.from == Producer::RX_STAGE; })));
        expect_equals("the worker's events", 1u, static_cast<size_t>(std::count_if(worker.bursts.begin(), worker.bursts.end(), [](const Collected& c) { return c.from == Producer::DECODE_WORKER; })));
        expect_equals("one burst went through the DecodeQueue", 1, worker.pushed);
        expect_equals("the small burst was decoded whole by the probe instance", 1, worker.stats.probe_decoded);
        expect_equals("the worker decoded one", 1, worker.worker_stats.decoded);
        expect_equals("nothing dropped", 0, worker.dropped);
    });
    it("compaction does not change the events: a small stream buffer (compact on) gives what a large one without compaction gives", [] {
        // 15 s of stream at 150 kS/s with a burst every 4 s: the buffer of 2 M core samples (8.8 s) must compact
        BurstSpec specs[3] = {{TYPE_DATA, true, 10, 0, 40, 21}, {TYPE_DATA, true, 6, 0, 300, 22}, {TYPE_DATA, true, 10, 0, 40, 23}};
        const TestStream st = make_stream(RATE, specs, 3, 150000, 600000, 150000, 0.01f, 9);
        RunConfig big = default_run(RATE);
        big.rx.compact = false;
        big.rx.y_cap = int64_t{1} << 22;
        RunConfig small = default_run(RATE);
        small.rx.y_cap = int64_t{1} << 21;   // compaction starts at about 1.0 M samples
        small.rx.compact = true;
        const RunResult a = run_stream(st, big), b = run_stream(st, small);
        assert_equals("the same number of events", a.bursts.size(), b.bursts.size());   // a failed header ahead of a burst (requirement R1) may add one: the same with and without
        int32_t decoded = 0;
        for (size_t i = 0; i < a.bursts.size(); i++) {
            expect_true("event " + std::to_string(i) + " identical", same_event(a.bursts[i], b.bursts[i]));
            if (a.bursts[i].burst.status == DemodStatus::PAYLOAD_DECODED)
                decoded++;
        }
        expect_equals("the three bursts decoded", 3, decoded);
        expect_true("the stream was longer than the compacting buffer", st.n * 566 / 375 > (int64_t{1} << 21));
    });
    it("a full ACK request queue is counted (never waited for) and reported as a STATUS event; the events are all there", [] {
        const TestStream st = three_bursts();
        RunConfig rc = default_run(RATE);
        rc.ack_capacity = 1;
        rc.rx.result_slots = 8;
        // the harness drains the queue after every block: the three results arrive in different blocks, so none is refused; a stage that is not drained is tested below
        EventQueue events = assert_ok("events", EventQueue::create(EventQueueConfig{64, 256}));
        AckRequestQueue acks = assert_ok("acks", AckRequestQueue::create(1));
        RxStage stage = assert_ok("stage", RxStage::create(rc.rx, Nullable<DecodeQueue>(), NonNull<EventQueue>(events), NonNull<AckRequestQueue>(acks)));
        for (int64_t k = 0; (k + 1) * RX_BLOCK_DEFAULT <= st.n; k++)
            assert_ok("block", stage.process_block(Span<const Cf>(st.samples.data() + k * RX_BLOCK_DEFAULT, RX_BLOCK_DEFAULT), DeviceSample((k + 1) * RX_BLOCK_DEFAULT)));
        expect_equals("one ACK request fits", 1, stage.stats().ack_requests_posted);
        expect_equals("the two others are counted", 2, stage.stats().ack_requests_dropped);
        int32_t n_burst = 0, n_full = 0;
        Event e;
        while (events.pop(Producer::RX_STAGE, e)) {
            if (e.kind == EventKind::BURST_RECEIVED)
                n_burst++;
            if (e.kind == EventKind::STATUS && e.status.code == StatusCode::ACK_REQUEST_QUEUE_FULL)
                n_full++;
        }
        expect_equals("all three results were reported", 3, n_burst);
        expect_equals("a STATUS event per refused request", 2, n_full);
    });
    it("a full result slot pool drops the user bytes, posts the event with slot -1 and counts it", [] {
        const TestStream st = three_bursts();
        RunConfig rc = default_run(RATE);
        rc.rx.result_slots = 1;
        rc.release_slots = false;   // the consumer never releases: the first decoded payload holds the one slot
        const RunResult r = run_stream(st, rc);
        assert_equals("three events", 3u, r.bursts.size());
        const std::vector<Collected> ev = by_start(r.bursts);
        expect_true("the first decoded payload kept its bytes", ev[1].burst.slot >= 0 && ev[1].burst.n_user == 40 && ev[1].user == user_pattern(12, 40));
        expect_true("the second decoded payload has no slot and no bytes", ev[2].burst.status == DemodStatus::PAYLOAD_DECODED && ev[2].burst.slot == -1 && ev[2].burst.n_user == 0);
        expect_equals("one miss counted", 1, r.stats.result_slots_full);
        bool status_seen = false;
        for (const Event& e : r.statuses)
            status_seen = status_seen || (e.kind == EventKind::STATUS && e.status.code == StatusCode::RESULT_SLOTS_FULL);
        expect_true("RESULT_SLOTS_FULL was posted", status_seen);
    });
    it("an ACK burst and a header-only burst of type ACK post no ACK request (an ACK is never answered)", [] {
        const BurstSpec specs[2] = {{TYPE_ACK, false, 0, 0, 0, 31}, {TYPE_DATA, true, 10, 0, 40, 32}};
        const TestStream st = make_stream(RATE, specs, 2, 150000, 100000, 200000, 0.01f, 5);
        const RunResult r = run_stream(st, default_run(RATE));
        int32_t with_header = 0;   // a failed header before the data burst (the receiver's known "HEADER_FAILED, then decoded" case, requirement R1) is not counted
        for (const Collected& c : r.bursts)
            if (c.burst.header_ok)
                with_header++;
        expect_equals("two bursts with a valid header", 2, with_header);
        assert_equals("one ACK request, for the data burst", 1u, r.rx_acks.size());
        expect_equals("its sequence", 32, r.rx_acks[0].candidate.header.seq);
    });
    it("task 0092 A: a constant line 22 dB above the noise (the HAT's RX DC against its floor) is removed: the burst decodes and the DC estimate is the line", [] {
        const BurstSpec spec = {TYPE_DATA, true, 10, 0, 300, 41};
        TestStream st = make_stream(RATE, &spec, 1, 300000, 100000, 300000, 0.01f, 3);
        for (int64_t i = 0; i < st.n; i++)
            st.samples[i] += Cf(0.07f, -0.07f);   // -20 dBFS against -41.8 dBFS of noise
        EventQueue events = assert_ok("events", EventQueue::create(EventQueueConfig{64, 256}));
        AckRequestQueue acks = assert_ok("acks", AckRequestQueue::create(8));
        RxConfig rc = default_run(RATE).rx;
        rc.dc_remove = true;
        RxStage stage = assert_ok("stage", RxStage::create(rc, Nullable<DecodeQueue>(), NonNull<EventQueue>(events), NonNull<AckRequestQueue>(acks)));
        expect_true("the DC stage is on", stage.dc_on());
        int32_t decoded = 0;
        for (int64_t k = 0; (k + 1) * RX_BLOCK_DEFAULT <= st.n; k++) {
            assert_ok("block", stage.process_block(Span<const Cf>(st.samples.data() + k * RX_BLOCK_DEFAULT, RX_BLOCK_DEFAULT), DeviceSample((k + 1) * RX_BLOCK_DEFAULT)));
            Event e;
            while (events.pop(Producer::RX_STAGE, e))
                if (e.kind == EventKind::BURST_RECEIVED && e.burst.status == DemodStatus::PAYLOAD_DECODED) {
                    decoded++;
                    stage.result_slots().release(e.burst.slot);
                }
        }
        expect_equals("the burst decoded", 1, decoded);
        const DcStats ds = stage.dc().stats();
        expect_true("chunks were folded and the burst's chunks skipped", ds.folded > 100 && ds.skipped > 0);
        expect_true("the estimate is the line", std::abs(stage.dc().estimate() - std::complex<double>(0.07, -0.07)) < 1e-3);
    });
    it("the timing categories use the injected clock only: no clock, no time", [] {
        const TestStream st = three_bursts();
        const RunResult r = run_stream(st, default_run(RATE));
        for (int32_t c = 0; c < C_COUNT; c++)
            expect_equals(std::string("category ") + CAT_NAMES[c] + " without a clock", 0.0, r.stats.cpu[c]);
        expect_true("the categories' calls are counted only while measuring", r.stats.calls[C_ADAPTER] == 0);
    });
});
