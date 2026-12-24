// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "transceiver/ack_request_queue.h"

#include "base/error_or.h"

namespace modem {

ErrorOr<AckRequestQueue> AckRequestQueue::create(int32_t capacity) {
    SpscIndex index = TRY(SpscIndex::create(capacity));
    Buffer<AckRequest> slots = TRY(Buffer<AckRequest>::create(capacity));
    return AckRequestQueue(std::move(index), std::move(slots));
}

bool AckRequestQueue::push(const AckRequest& request) {
    const int32_t slot = m_index.begin_write();
    if (slot < 0)
        return false;
    m_slots[slot] = request;
    m_index.commit_write();
    return true;
}

bool AckRequestQueue::pop(AckRequest& out) {
    const int32_t slot = m_index.begin_read();
    if (slot < 0)
        return false;
    out = m_slots[slot];
    m_index.commit_read();
    return true;
}

}  // namespace modem
