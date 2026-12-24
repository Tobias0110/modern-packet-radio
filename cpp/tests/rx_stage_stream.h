// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Test helpers of the RxStage / DecodeWorker suites (task 0096 A.5): a synthetic device-rate stream (weak noise plus bursts built with BurstBuilder and put on
// the device rate by TxRateAdapter) and a harness that runs it through an RxStage, optionally with a DecodeQueue and a DecodeWorker serviced after every
// block (step mode), and collects what the queues delivered: the BURST_RECEIVED events with their user bytes, the AckRequests, the STATUS and ERROR events.
#ifndef MODEM_TESTS_RX_STAGE_STREAM_H
#define MODEM_TESTS_RX_STAGE_STREAM_H

#include <complex>
#include <cstdint>
#include <cstring>
#include <vector>

#include "base/buffer.h"
#include "dsp/tx_rate_adapter.h"
#include "frame/header.h"
#include "modem_constants.h"
#include "test_framework.h"
#include "transceiver/ack_request_queue.h"
#include "transceiver/decode_queue.h"
#include "transceiver/decode_worker.h"
#include "transceiver/event_queue.h"
#include "transceiver/rx_stage.h"
#include "tx/burst.h"

namespace rx_stage_test {

typedef std::complex<float> Cf;

struct BurstSpec {
    uint8_t type;        // TYPE_DATA / TYPE_ACK
    bool has_payload;
    int32_t mode, rate;
    int32_t n_user;
    uint16_t seq;
};

inline std::vector<uint8_t> user_pattern(uint16_t seq, int32_t n) {
    std::vector<uint8_t> user(static_cast<size_t>(n));
    for (int32_t i = 0; i < n; i++)
        user[static_cast<size_t>(i)] = static_cast<uint8_t>((i * 37 + seq * 11 + 5) & 0xFF);
    return user;
}

struct TestStream {
    modem::Buffer<Cf> samples;
    int64_t n;
    int64_t at[8];   // device sample of the start of each burst
};

inline void fill_noise(Cf* x, int64_t n, float a, uint32_t& seed) {
    for (int64_t i = 0; i < n; i++) {
        seed = seed * 1664525u + 1013904223u;
        const float re = (static_cast<float>(seed >> 8) / 16777216.0f - 0.5f) * 2.0f * a;
        seed = seed * 1664525u + 1013904223u;
        const float im = (static_cast<float>(seed >> 8) / 16777216.0f - 0.5f) * 2.0f * a;
        x[i] = Cf(re, im);
    }
}

// lead noise samples, the bursts separated by `gap`, `tail` noise samples at the end (device rate)
inline TestStream make_stream(int32_t device_rate, const BurstSpec* bursts, int32_t n_bursts, int64_t lead, int64_t gap, int64_t tail, float noise, uint32_t seed) {
    using namespace modem;
    BurstBuilder builder = test_framework::assert_ok("builder", BurstBuilder::create(MAX_USER_BYTES, KAISER_BETA));
    TxRateAdapter rs = test_framework::assert_ok("tx adapter", TxRateAdapter::create(device_rate));
    Buffer<Cf> burst = test_framework::assert_ok("burst buffer", Buffer<Cf>::create(test_framework::assert_ok("max length", builder.max_burst_length())));
    std::vector<Buffer<Cf>> dev;
    int64_t total = lead;
    int64_t at[8] = {};
    for (int32_t b = 0; b < n_bursts; b++) {
        const BurstSpec& sp = bursts[b];
        Header h = header_defaults();
        h.type = sp.type;
        h.dest = AddressHash(0x1234);
        h.seq = sp.seq;
        test_framework::assert_ok("source", header_set_source(h, Span<const uint8_t>(reinterpret_cast<const uint8_t*>("OE3TEC"), 6)));
        const std::vector<uint8_t> user = user_pattern(sp.seq, sp.has_payload ? sp.n_user : 0);
        const int32_t n = test_framework::assert_ok("burst length", builder.burst_length(sp.has_payload, sp.mode, sp.rate, sp.has_payload ? sp.n_user : 1));
        test_framework::assert_ok("build", builder.build_burst(h, sp.has_payload, sp.mode, sp.rate, sp.has_payload ? Span<const uint8_t>(user.data(), static_cast<ptrdiff_t>(user.size())) : Span<const uint8_t>(),
                                                               burst_render_defaults(), burst.slice(0, n)));
        const int64_t n_dev = rs.output_length(n);
        dev.push_back(test_framework::assert_ok("device burst", Buffer<Cf>::create(n_dev)));
        rs.resample(burst.const_span().slice(0, n), 0, dev.back().span());
        at[b] = total;
        total += n_dev + gap;
    }
    total += tail - gap;
    Buffer<Cf> samples = test_framework::assert_ok("stream", Buffer<Cf>::create(total));
    uint32_t s = seed;
    fill_noise(samples.data(), total, noise, s);
    for (int32_t b = 0; b < n_bursts; b++)
        for (ptrdiff_t i = 0; i < dev[static_cast<size_t>(b)].size(); i++)
            samples[at[b] + i] += dev[static_cast<size_t>(b)][i];
    TestStream st{std::move(samples), total, {}};
    for (int32_t b = 0; b < 8; b++)
        st.at[b] = at[b];
    return st;
}

struct Collected {
    modem::Producer from;
    modem::BurstReceivedEvent burst;
    std::vector<uint8_t> user;
};

struct RunConfig {
    modem::RxConfig rx;
    bool use_worker = false;          // RxConfig::worker_decode plus a DecodeQueue and a DecodeWorker serviced after every block
    int32_t ack_capacity = 64;
    int32_t worker_result_slots = 8;
    bool release_slots = true;        // false: the consumer keeps the result slots
    int32_t waiting = 2;              // the decode queue's waiting capacity
    int64_t slot_samples = 1 << 19;
};

struct RunResult {
    std::vector<Collected> bursts;           // in the order the harness popped them
    std::vector<modem::AckRequest> rx_acks, worker_acks;
    std::vector<modem::Event> statuses;      // STATUS and ERROR events
    modem::RxStats stats;
    modem::DecodeWorkerStats worker_stats;
    int64_t pushed = 0, dropped = 0;
    int32_t n_pending = 0;
};

inline RunConfig default_run(int32_t device_rate) {
    RunConfig rc;
    rc.rx.device_rate = device_rate;
    rc.rx.y_cap = int64_t{1} << 21;
    rc.rx.v3b = false;   // the tests do not depend on the V3b default
    rc.rx.dc_fit = false;
    return rc;
}

inline void drain(modem::EventQueue& events, modem::Producer producer, modem::ResultSlots& slots, bool release, RunResult& out) {
    using namespace modem;
    Event e;
    while (events.pop(producer, e)) {
        if (e.kind == EventKind::BURST_RECEIVED) {
            Collected c{producer, e.burst, {}};
            if (e.burst.slot >= 0) {
                const Span<const uint8_t> v = slots.view(e.burst.slot, e.burst.n_user);
                c.user.assign(v.data(), v.data() + v.size());
                if (release)
                    slots.release(e.burst.slot);
            }
            out.bursts.push_back(c);
        } else {
            out.statuses.push_back(e);
        }
    }
}

inline void drain_acks(modem::AckRequestQueue& q, std::vector<modem::AckRequest>& out) {
    modem::AckRequest r;
    while (q.pop(r))
        out.push_back(r);
}

inline RunResult run_stream(const TestStream& st, const RunConfig& rc) {
    using namespace modem;
    using namespace test_framework;
    RunConfig cfg = rc;
    cfg.rx.worker_decode = rc.use_worker;
    EventQueue events = assert_ok("events", EventQueue::create(EventQueueConfig{64, 256}));
    AckRequestQueue rx_acks = assert_ok("rx acks", AckRequestQueue::create(cfg.ack_capacity));
    AckRequestQueue worker_acks = assert_ok("worker acks", AckRequestQueue::create(cfg.ack_capacity));
    DecodeQueue queue = assert_ok("decode queue", DecodeQueue::create(DecodeQueueConfig{cfg.waiting, cfg.slot_samples}));
    RxStage stage = assert_ok("stage", RxStage::create(cfg.rx, cfg.use_worker ? Nullable<DecodeQueue>(queue) : Nullable<DecodeQueue>(), NonNull<EventQueue>(events), NonNull<AckRequestQueue>(rx_acks)));
    DecodeWorker worker = assert_ok("worker", DecodeWorker::create(DecodeWorkerConfig{cfg.rx.device_rate, cfg.rx.v3b, cfg.rx.dc_fit, cfg.worker_result_slots}, NonNull<DecodeQueue>(queue),
                                                                   NonNull<EventQueue>(events), NonNull<AckRequestQueue>(worker_acks)));
    RunResult out;
    const int32_t block = cfg.rx.block;
    for (int64_t k = 0; (k + 1) * block <= st.n; k++) {
        assert_ok("process_block", stage.process_block(Span<const Cf>(st.samples.data() + k * block, block), DeviceSample((k + 1) * block)));
        if (cfg.use_worker)
            while (worker.service() != DecodeServiceStatus::IDLE) {
            }
        drain(events, Producer::RX_STAGE, stage.result_slots(), cfg.release_slots, out);
        drain(events, Producer::DECODE_WORKER, worker.result_slots(), cfg.release_slots, out);
        drain_acks(rx_acks, out.rx_acks);
        drain_acks(worker_acks, out.worker_acks);
    }
    out.stats = stage.stats();
    out.worker_stats = worker.stats();
    out.pushed = queue.pushed();
    out.dropped = queue.dropped();
    out.n_pending = stage.n_pending();
    return out;
}

}  // namespace rx_stage_test

#endif
