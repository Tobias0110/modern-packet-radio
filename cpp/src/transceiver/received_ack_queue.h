// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// ReceivedAckQueue (task 0097 D.2): the RX stage (producer) posts every ACK burst it decodes, the TX path (consumer) matches it to the exchange in progress. Single producer,
// single consumer, fixed capacity (the call site states it), copy in and out, no allocation after create(), never blocks. A full queue refuses the push and writes
// nothing: the RX stage counts the drop (an ACK that is lost like one that never arrived: the exchange times out).
#ifndef MODEM_TRANSCEIVER_RECEIVED_ACK_QUEUE_H
#define MODEM_TRANSCEIVER_RECEIVED_ACK_QUEUE_H

#include <cstdint>
#include <utility>

#include "base/buffer.h"
#include "base/spsc_index.h"
#include "forward.h"
#include "transceiver/received_ack.h"

namespace modem {

class ReceivedAckQueue {
public:
    // Errors: capacity below 1 (SIZE_OUT_OF_RANGE), out of memory.
    static ErrorOr<ReceivedAckQueue> create(int32_t capacity);

    // Producer (RX stage). false = full, nothing written.
    bool push(const ReceivedAck& ack);
    // Consumer (TX path). false = empty, `out` untouched.
    bool pop(ReceivedAck& out);
    int32_t size() const { return m_index.size(); }
    int32_t capacity() const { return m_index.capacity(); }

private:
    ReceivedAckQueue(SpscIndex&& index, Buffer<ReceivedAck>&& slots) : m_index(std::move(index)), m_slots(std::move(slots)) {}

    SpscIndex m_index;
    Buffer<ReceivedAck> m_slots;
};

}  // namespace modem

#endif
