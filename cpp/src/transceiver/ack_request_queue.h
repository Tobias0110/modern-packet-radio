// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// AckRequestQueue (task 0096 A; design note 4.5, burst-transceiver-design.md part 3): the deciding threads (RX stage, decode worker) post a
// candidate for the receiver's ACK, the TX thread takes it. Single producer, single consumer, fixed capacity (the call site states it; 8 in step 1),
// copy in and out, no allocation after create(), never blocks. A full queue refuses the push and writes nothing: the caller counts it
// (StatusCode::ACK_REQUEST_QUEUE_FULL). With several deciding threads each has its own queue (one producer each).
#ifndef MODEM_TRANSCEIVER_ACK_REQUEST_QUEUE_H
#define MODEM_TRANSCEIVER_ACK_REQUEST_QUEUE_H

#include <cstdint>
#include <utility>

#include "base/buffer.h"
#include "base/spsc_index.h"
#include "forward.h"
#include "transceiver/ack_request.h"

namespace modem {

class AckRequestQueue {
public:
    // Errors: capacity below 1 (SIZE_OUT_OF_RANGE), out of memory.
    static ErrorOr<AckRequestQueue> create(int32_t capacity);

    // Producer. false = full, nothing written.
    bool push(const AckRequest& request);
    // Consumer. false = empty, `out` untouched.
    bool pop(AckRequest& out);
    // Queued requests (a snapshot, readable from both sides).
    int32_t size() const { return m_index.size(); }
    int32_t capacity() const { return m_index.capacity(); }

private:
    AckRequestQueue(SpscIndex&& index, Buffer<AckRequest>&& slots) : m_index(std::move(index)), m_slots(std::move(slots)) {}

    SpscIndex m_index;
    Buffer<AckRequest> m_slots;
};

}  // namespace modem

#endif
