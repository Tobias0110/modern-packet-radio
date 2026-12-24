// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// DecodeWorker (task 0096 A.3; burst-transceiver-design.md part 1, threading-model.md 2c and 2d): the full Demodulator instance and the result slots for the
// bursts the RX stage queued in the DecodeQueue. The class is not a thread: service() is one bounded unit of work (take one waiting burst, demodulate it,
// post its event and ACK request, release the slot) that the worker thread (core 2, SCHED_OTHER, resident) calls in a loop after wait_for_work(), and that
// step mode calls on the caller's thread after every block. The thread loop itself belongs to whoever owns the thread (a1_bench, later the layer's worker
// mode).
// Results: a BURST_RECEIVED event (Producer::DECODE_WORKER; `done` = the device counter at the block that queued the burst, DecodeJob::ready; the user bytes of
// a decoded payload in a result slot of this class until the reader of the event releases it; no free slot: the bytes are dropped, the event carries
// slot -1 and RESULT_SLOTS_FULL is counted and posted) and, for a burst with a valid header of type DATA, an AckRequest (its `ready` = DecodeJob::ready; the
// TX path adds the decode latency model). A full AckRequestQueue is counted, never waited for. A demodulate() failure is an ERROR event and FAILED.
#ifndef MODEM_TRANSCEIVER_DECODE_WORKER_H
#define MODEM_TRANSCEIVER_DECODE_WORKER_H

#include <cstdint>

#include "base/pointers.h"
#include "dsp/rate_adapter.h"
#include "forward.h"
#include "rx/demodulator.h"
#include "transceiver/result_slots.h"

namespace modem {

enum class DecodeServiceStatus : uint8_t {
    IDLE,      // nothing was waiting
    DECODED,   // one burst was demodulated (whatever its status: the event carries it)
    FAILED,    // demodulate() returned an Error: an ERROR event was posted
};
const char* status_name(DecodeServiceStatus status);
bool status_succeeded(DecodeServiceStatus status);

struct DecodeWorkerConfig {
    int32_t device_rate;     // RxConfig::device_rate: the worker's own rate adapter instance converts a burst end to a device sample (position conversion only, no samples)
    bool v3b;                // the V3b equaliser of the worker's Demodulator (RxConfig::v3b of the stage)
    bool dc_fit;             // the DC regressor (RxConfig::dc_fit)
    int32_t result_slots;    // RX_RESULT_SLOTS_DEFAULT for the product
};

// Counters of the worker; plain integers written by the thread that calls service(): read them from that thread or after it has stopped.
struct DecodeWorkerStats {
    int64_t decoded, failed;
    int64_t ack_requests_posted, ack_requests_dropped;
    int64_t result_slots_full;
};

class DecodeWorker {
public:
    // The queues outlive the worker: the decode queue (consumer side), the events (Producer::DECODE_WORKER), the worker's own AckRequestQueue (one per deciding thread).
    // Errors: the demodulator's and the result slots', out of memory.
    static ErrorOr<DecodeWorker> create(const DecodeWorkerConfig& config, NonNull<DecodeQueue> queue, NonNull<EventQueue> events, NonNull<AckRequestQueue> ack_requests);

    DecodeWorker(DecodeWorker&& other);   // set-up only
    DecodeWorker(const DecodeWorker&) = delete;
    DecodeWorker& operator=(const DecodeWorker&) = delete;
    DecodeWorker& operator=(DecodeWorker&&) = delete;

    DecodeServiceStatus service();
    // Blocks on the decode queue's condition variable until a burst is waiting, the queue is closed or timeout_ms has passed (0 = no wait). True when a burst waits.
    bool wait_for_work(int32_t timeout_ms);

    ResultSlots& result_slots() { return m_slots; }   // the reader of the events of Producer::DECODE_WORKER reads and releases the slots they name
    const DecodeWorkerStats& stats() const { return m_stats; }
    uint64_t last_pushed_stamp() const { return m_last_pushed_stamp; }   // DecodeJob::pushed_stamp of the burst the last service() took

private:
    DecodeWorker(NonNull<DecodeQueue> queue, NonNull<EventQueue> events, NonNull<AckRequestQueue> ack_requests, Demodulator&& demod, ResultSlots&& slots, RateAdapter&& adapter);
    void post_status(StatusCode code, int64_t value, DeviceSample sample);

    NonNull<DecodeQueue> m_queue;
    NonNull<EventQueue> m_events;
    NonNull<AckRequestQueue> m_ack_requests;
    Demodulator m_demod;
    ResultSlots m_slots;
    RateAdapter m_adapter;   // for device_position() only
    DecodeWorkerStats m_stats;
    uint64_t m_last_pushed_stamp;
};

}  // namespace modem

#endif
