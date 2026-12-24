// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "transceiver/decode_worker.h"

#include <complex>
#include <cstring>
#include <utility>

#include "base/error_or.h"
#include "transceiver/ack_request_queue.h"
#include "transceiver/burst_report.h"
#include "transceiver/decode_queue.h"
#include "transceiver/event_queue.h"

namespace modem {

const char* status_name(DecodeServiceStatus status) {
    switch (status) {
        case DecodeServiceStatus::IDLE: return "IDLE";
        case DecodeServiceStatus::DECODED: return "DECODED";
        case DecodeServiceStatus::FAILED: return "FAILED";
    }
    return "?";
}

bool status_succeeded(DecodeServiceStatus status) { return status != DecodeServiceStatus::FAILED; }

DecodeWorker::DecodeWorker(NonNull<DecodeQueue> queue, NonNull<EventQueue> events, NonNull<AckRequestQueue> ack_requests, Demodulator&& demod, ResultSlots&& slots, RateAdapter&& adapter)
    : m_queue(queue), m_events(events), m_ack_requests(ack_requests), m_demod(std::move(demod)), m_slots(std::move(slots)), m_adapter(std::move(adapter)), m_stats(), m_last_pushed_stamp(0) {}

DecodeWorker::DecodeWorker(DecodeWorker&&) = default;

ErrorOr<DecodeWorker> DecodeWorker::create(const DecodeWorkerConfig& config, NonNull<DecodeQueue> queue, NonNull<EventQueue> events, NonNull<AckRequestQueue> ack_requests) {
    Demodulator demod = TRY(Demodulator::create());
    demod.set_v3b(config.v3b);
    demod.set_dc_fit(config.dc_fit);
    ResultSlots slots = TRY(ResultSlots::create(config.result_slots));
    RateAdapter adapter = TRY(RateAdapter::create(config.device_rate, 1));
    return DecodeWorker(queue, events, ack_requests, std::move(demod), std::move(slots), std::move(adapter));
}

bool DecodeWorker::wait_for_work(int32_t timeout_ms) { return m_queue->wait_for_work(timeout_ms); }

void DecodeWorker::post_status(StatusCode code, int64_t value, DeviceSample sample) {
    Event event{};
    event.kind = EventKind::STATUS;
    event.producer = Producer::DECODE_WORKER;
    event.sample = sample;
    event.status.code = code;
    event.status.value = value;
    m_events->post(Producer::DECODE_WORKER, event);
}

DecodeServiceStatus DecodeWorker::service() {
    const int32_t slot = m_queue->take();
    if (slot < 0)
        return DecodeServiceStatus::IDLE;
    const DecodeJob job = m_queue->job(slot);   // a copy: the slot is released below
    m_last_pushed_stamp = job.pushed_stamp;
    auto r_or = m_demod.demodulate(m_queue->samples(slot), job.first, job.candidate);
    if (r_or.is_error()) {
        Event event{};
        event.kind = EventKind::ERROR;
        event.producer = Producer::DECODE_WORKER;
        event.sample = job.ready;
        event.error.code = r_or.error().code();
        event.error.origin = Producer::DECODE_WORKER;
        event.error.value = job.candidate.edge;
        m_events->post(Producer::DECODE_WORKER, event);
        m_stats.failed++;
        m_queue->release(slot);
        return DecodeServiceStatus::FAILED;
    }
    const BurstResult r = r_or.release_value();
    Event event{};
    event.kind = EventKind::BURST_RECEIVED;
    event.producer = Producer::DECODE_WORKER;
    event.sample = job.ready;
    event.burst = make_burst_event(r, job.ready);
    if (r.status == DemodStatus::PAYLOAD_DECODED && r.user_bytes > 0) {
        const int32_t n = r.user_bytes < MAX_USER_BYTES ? r.user_bytes : MAX_USER_BYTES;
        const int32_t user_slot = m_slots.acquire();
        if (user_slot >= 0) {
            memcpy(m_slots.writable(user_slot).data(), m_demod.user().data(), static_cast<size_t>(n));
            m_slots.publish(user_slot);
            event.burst.n_user = n;
            event.burst.slot = user_slot;
        } else {
            m_stats.result_slots_full++;
            post_status(StatusCode::RESULT_SLOTS_FULL, m_stats.result_slots_full, job.ready);
        }
    }
    m_events->post(Producer::DECODE_WORKER, event);
    if (is_ack_candidate(r)) {
        AckRequest request{};
        request.candidate = make_ack_candidate(r, m_demod.user(), m_adapter.device_position(CoreSample(r.start + r.burst_samples)));
        request.ready = job.ready;
        if (m_ack_requests->push(request)) {
            m_stats.ack_requests_posted++;
        } else {
            m_stats.ack_requests_dropped++;
            post_status(StatusCode::ACK_REQUEST_QUEUE_FULL, m_stats.ack_requests_dropped, job.ready);
        }
    }
    m_stats.decoded++;
    m_queue->release(slot);
    return DecodeServiceStatus::DECODED;
}

}  // namespace modem
