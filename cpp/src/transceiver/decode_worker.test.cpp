// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// DecodeWorker (task 0096 A.3): service() on an empty queue is IDLE; a burst the RX stage queued is decoded (event of Producer::DECODE_WORKER with the sent header,
// the user bytes in a result slot of the worker, the AckRequest with `ready` = the block that queued it); a full result slot pool and a full AckRequestQueue
// are counted and posted as STATUS events, never waited for; and the worker thread loop (wait_for_work, service, close) with the RX stage on another thread
// (the TSan build runs it: modem_tests --suite DecodeWorker). The equivalence with the single-thread mode is rx_stage.test.cpp's.
#include "transceiver/decode_worker.h"

#include <atomic>
#include <cstring>
#include <thread>
#include <vector>

#include "rx_stage_stream.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;
using namespace rx_stage_test;

namespace {

constexpr int32_t RATE = 150000;

// two large data bursts (both go through the DecodeQueue) and a header-only one
const BurstSpec BURSTS[3] = {
    {TYPE_DATA, true, 6, 0, 800, 51},
    {TYPE_DATA, true, 6, 0, 900, 52},
    {TYPE_DATA, false, 0, 0, 0, 53},
};

}  // namespace

static TestSuite decode_worker_suite("DecodeWorker", [](Tester& it) {
    it("the service status has names and only FAILED is not a success", [] {
        expect_equals("IDLE", std::string("IDLE"), std::string(status_name(DecodeServiceStatus::IDLE)));
        expect_equals("DECODED", std::string("DECODED"), std::string(status_name(DecodeServiceStatus::DECODED)));
        expect_equals("FAILED", std::string("FAILED"), std::string(status_name(DecodeServiceStatus::FAILED)));
        expect_true("IDLE succeeded", status_succeeded(DecodeServiceStatus::IDLE));
        expect_true("DECODED succeeded", status_succeeded(DecodeServiceStatus::DECODED));
        expect_true("FAILED did not", !status_succeeded(DecodeServiceStatus::FAILED));
    });
    it("service() on an empty queue is IDLE and wait_for_work times out", [] {
        EventQueue events = assert_ok("events", EventQueue::create(EventQueueConfig{8, 8}));
        AckRequestQueue acks = assert_ok("acks", AckRequestQueue::create(4));
        DecodeQueue queue = assert_ok("queue", DecodeQueue::create(DecodeQueueConfig{2, 8192}));
        DecodeWorker worker = assert_ok("worker", DecodeWorker::create(DecodeWorkerConfig{RATE, false, false, 2}, NonNull<DecodeQueue>(queue), NonNull<EventQueue>(events), NonNull<AckRequestQueue>(acks)));
        expect_true("IDLE", worker.service() == DecodeServiceStatus::IDLE);
        expect_true("no work within 20 ms", !worker.wait_for_work(20));
        Event e;
        expect_true("no event", !events.pop(Producer::DECODE_WORKER, e));
        expect_equals("nothing decoded", 0, worker.stats().decoded);
    });
    it("a queued burst is decoded: event of the worker with the sent header, user bytes in the worker's slot, the AckRequest with ready = the block that queued it", [] {
        const TestStream st = make_stream(RATE, BURSTS, 3, 150000, 100000, 200000, 0.01f, 11);
        RunConfig rc = default_run(RATE);
        rc.use_worker = true;
        const RunResult r = run_stream(st, rc);
        int32_t from_worker = 0;
        for (const Collected& c : r.bursts) {
            if (c.from != Producer::DECODE_WORKER)
                continue;
            from_worker++;
            expect_true("a decoded payload", c.burst.status == DemodStatus::PAYLOAD_DECODED && c.burst.header_ok);
            expect_true("its user bytes are the sent ones", c.user == user_pattern(c.burst.header.seq, c.burst.header.seq == 51 ? 800 : 900));
            expect_equals("every codeword correct", static_cast<uint16_t>((1u << c.burst.n_codewords) - 1u), c.burst.cw_ok);
        }
        expect_equals("both large bursts came from the worker", 2, from_worker);
        expect_equals("the header-only burst came from the stage", 1u, r.bursts.size() - static_cast<size_t>(from_worker));
        assert_equals("the worker's ACK requests", 2u, r.worker_acks.size());
        assert_equals("the stage's ACK request (header-only data burst)", 1u, r.rx_acks.size());
        for (const AckRequest& a : r.worker_acks) {
            bool matched = false;
            for (const Collected& c : r.bursts)
                if (c.from == Producer::DECODE_WORKER && c.burst.header.seq == a.candidate.header.seq)
                    matched = a.ready == c.burst.done && a.candidate.payload_demodulated && a.candidate.cw_ok == c.burst.cw_ok && a.candidate.burst_end.index() > 0;
            expect_true("ready = done of the event, candidate from the same result", matched);
        }
        expect_equals("two decoded", 2, r.worker_stats.decoded);
        expect_equals("none failed", 0, r.worker_stats.failed);
    });
    it("no free result slot: the user bytes are dropped, the event has slot -1, RESULT_SLOTS_FULL is counted and posted", [] {
        const TestStream st = make_stream(RATE, BURSTS, 3, 150000, 100000, 200000, 0.01f, 11);
        RunConfig rc = default_run(RATE);
        rc.use_worker = true;
        rc.worker_result_slots = 1;
        rc.release_slots = false;
        const RunResult r = run_stream(st, rc);
        int32_t with_bytes = 0, without = 0;
        for (const Collected& c : r.bursts) {
            if (c.from != Producer::DECODE_WORKER)
                continue;
            if (c.burst.slot >= 0 && c.burst.n_user > 0)
                with_bytes++;
            else if (c.burst.slot == -1 && c.burst.n_user == 0 && c.burst.status == DemodStatus::PAYLOAD_DECODED)
                without++;
        }
        expect_equals("the first burst kept its bytes", 1, with_bytes);
        expect_equals("the second lost them", 1, without);
        expect_equals("counted", 1, r.worker_stats.result_slots_full);
        bool posted = false;
        for (const Event& e : r.statuses)
            posted = posted || (e.kind == EventKind::STATUS && e.producer == Producer::DECODE_WORKER && e.status.code == StatusCode::RESULT_SLOTS_FULL);
        expect_true("the STATUS event", posted);
    });
    it("a full AckRequestQueue of the worker is counted and posted, the events are all there", [] {
        const TestStream st = make_stream(RATE, BURSTS, 3, 150000, 100000, 200000, 0.01f, 11);
        EventQueue events = assert_ok("events", EventQueue::create(EventQueueConfig{64, 256}));
        AckRequestQueue rx_acks = assert_ok("rx acks", AckRequestQueue::create(8));
        AckRequestQueue worker_acks = assert_ok("worker acks", AckRequestQueue::create(1));   // never drained
        DecodeQueue queue = assert_ok("queue", DecodeQueue::create(DecodeQueueConfig{2, 1 << 19}));
        RxConfig rx = default_run(RATE).rx;
        rx.worker_decode = true;
        RxStage stage = assert_ok("stage", RxStage::create(rx, Nullable<DecodeQueue>(queue), NonNull<EventQueue>(events), NonNull<AckRequestQueue>(rx_acks)));
        DecodeWorker worker = assert_ok("worker", DecodeWorker::create(DecodeWorkerConfig{RATE, false, false, 8}, NonNull<DecodeQueue>(queue), NonNull<EventQueue>(events), NonNull<AckRequestQueue>(worker_acks)));
        int32_t n_events = 0;
        for (int64_t k = 0; (k + 1) * RX_BLOCK_DEFAULT <= st.n; k++) {
            assert_ok("block", stage.process_block(Span<const Cf>(st.samples.data() + k * RX_BLOCK_DEFAULT, RX_BLOCK_DEFAULT), DeviceSample((k + 1) * RX_BLOCK_DEFAULT)));
            while (worker.service() != DecodeServiceStatus::IDLE) {
            }
            Event e;
            while (events.pop(Producer::DECODE_WORKER, e))
                if (e.kind == EventKind::BURST_RECEIVED) {
                    n_events++;
                    if (e.burst.slot >= 0)
                        worker.result_slots().release(e.burst.slot);
                }
            while (events.pop(Producer::RX_STAGE, e))
                if (e.kind == EventKind::BURST_RECEIVED && e.burst.slot >= 0)
                    stage.result_slots().release(e.burst.slot);
            AckRequest drop;
            while (rx_acks.pop(drop)) {
            }
        }
        expect_equals("both worker events delivered", 2, n_events);
        expect_equals("one ACK request fits", 1, worker.stats().ack_requests_posted);
        expect_equals("the other is counted", 1, worker.stats().ack_requests_dropped);
    });
    it("the worker thread loop: wait_for_work / service on one thread while the RX stage runs on another; close() ends it after the queue is empty", [] {
        const TestStream st = make_stream(RATE, BURSTS, 3, 150000, 100000, 200000, 0.01f, 11);
        EventQueue events = assert_ok("events", EventQueue::create(EventQueueConfig{64, 256}));
        AckRequestQueue rx_acks = assert_ok("rx acks", AckRequestQueue::create(16));
        AckRequestQueue worker_acks = assert_ok("worker acks", AckRequestQueue::create(16));
        DecodeQueue queue = assert_ok("queue", DecodeQueue::create(DecodeQueueConfig{2, 1 << 19}));
        RxConfig rx = default_run(RATE).rx;
        rx.worker_decode = true;
        RxStage stage = assert_ok("stage", RxStage::create(rx, Nullable<DecodeQueue>(queue), NonNull<EventQueue>(events), NonNull<AckRequestQueue>(rx_acks)));
        DecodeWorker worker = assert_ok("worker", DecodeWorker::create(DecodeWorkerConfig{RATE, false, false, 8}, NonNull<DecodeQueue>(queue), NonNull<EventQueue>(events), NonNull<AckRequestQueue>(worker_acks)));
        std::atomic<int32_t> decoded(0);
        std::thread worker_thread([&] {
            for (;;) {
                worker.wait_for_work(20);
                const bool closing = queue.closed();
                while (worker.service() == DecodeServiceStatus::DECODED)
                    decoded.fetch_add(1);
                if (closing)
                    break;
            }
        });
        // this thread: the RX stage and the reader of the stage's events; the worker's events are read after the join (its ring has one consumer)
        for (int64_t k = 0; (k + 1) * RX_BLOCK_DEFAULT <= st.n; k++) {
            assert_ok("block", stage.process_block(Span<const Cf>(st.samples.data() + k * RX_BLOCK_DEFAULT, RX_BLOCK_DEFAULT), DeviceSample((k + 1) * RX_BLOCK_DEFAULT)));
            Event e;
            while (events.pop(Producer::RX_STAGE, e))
                if (e.kind == EventKind::BURST_RECEIVED && e.burst.slot >= 0)
                    stage.result_slots().release(e.burst.slot);
        }
        queue.close();
        worker_thread.join();
        expect_equals("the worker decoded both large bursts", 2, decoded.load());
        int32_t n = 0;
        Event e;
        while (events.pop(Producer::DECODE_WORKER, e))
            if (e.kind == EventKind::BURST_RECEIVED) {
                n++;
                expect_true("decoded", e.burst.status == DemodStatus::PAYLOAD_DECODED);
                worker.result_slots().release(e.burst.slot);
            }
        expect_equals("two events of the worker", 2, n);
    });
});
