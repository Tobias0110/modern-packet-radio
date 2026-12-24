// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "transceiver/received_ack_queue.h"

#include "base/error_or.h"

namespace modem {

ErrorOr<ReceivedAckQueue> ReceivedAckQueue::create(int32_t capacity) {
    SpscIndex index = TRY(SpscIndex::create(capacity));
    Buffer<ReceivedAck> slots = TRY(Buffer<ReceivedAck>::create(capacity));
    return ReceivedAckQueue(std::move(index), std::move(slots));
}

bool ReceivedAckQueue::push(const ReceivedAck& ack) {
    const int32_t slot = m_index.begin_write();
    if (slot < 0)
        return false;
    m_slots[slot] = ack;
    m_index.commit_write();
    return true;
}

bool ReceivedAckQueue::pop(ReceivedAck& out) {
    const int32_t slot = m_index.begin_read();
    if (slot < 0)
        return false;
    out = m_slots[slot];
    m_index.commit_read();
    return true;
}

}  // namespace modem
