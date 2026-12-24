// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// OwnTxMarkQueue (task 0097 D.3): the TX path (producer) tells the RX stage (consumer) about each own transmission. Single producer, single consumer, fixed capacity
// (the call site states it), copy in and out, no allocation after create(), never blocks. A full queue refuses the push and writes nothing: the TX path then does not
// transmit (a transmission the receiver was not told about would be heard by it) and counts it.
#ifndef MODEM_TRANSCEIVER_OWN_TX_MARK_QUEUE_H
#define MODEM_TRANSCEIVER_OWN_TX_MARK_QUEUE_H

#include <cstdint>
#include <utility>

#include "base/buffer.h"
#include "base/spsc_index.h"
#include "forward.h"
#include "transceiver/own_tx_mark.h"

namespace modem {

class OwnTxMarkQueue {
public:
    // Errors: capacity below 1 (SIZE_OUT_OF_RANGE), out of memory.
    static ErrorOr<OwnTxMarkQueue> create(int32_t capacity);

    // Producer (TX path). false = full, nothing written.
    bool push(const OwnTxMark& mark);
    // Consumer (RX stage). false = empty, `out` untouched.
    bool pop(OwnTxMark& out);
    int32_t size() const { return m_index.size(); }
    int32_t capacity() const { return m_index.capacity(); }

private:
    OwnTxMarkQueue(SpscIndex&& index, Buffer<OwnTxMark>&& slots) : m_index(std::move(index)), m_slots(std::move(slots)) {}

    SpscIndex m_index;
    Buffer<OwnTxMark> m_slots;
};

}  // namespace modem

#endif
