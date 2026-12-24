// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "transceiver/burst_queue.h"

#include "base/check.h"
#include "base/error_or.h"
#include "base/string.h"

namespace modem {

BurstQueue::BurstQueue(int32_t slots) : m_slots(slots), m_waiting(0), m_next_seq(0), m_pushed(0), m_dropped(0), m_taken(0) {
    for (int32_t i = 0; i <= BURST_QUEUE_MAX_WAITING; i++) {
        m_state[i] = FREE;
        m_seq[i] = -1;
    }
}

ErrorOr<BurstQueue> BurstQueue::create(int32_t waiting_capacity) {
    if (waiting_capacity < 1 || waiting_capacity > BURST_QUEUE_MAX_WAITING)
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::format("burst queue: waiting capacity %d outside 1 .. %d", waiting_capacity, BURST_QUEUE_MAX_WAITING)};
    return BurstQueue(waiting_capacity + 1);
}

int32_t BurstQueue::begin_push(bool& dropped_waiting) {
    dropped_waiting = false;
    for (int32_t i = 0; i < m_slots; i++)
        if (m_state[i] == FILLING)
            fatal("BurstQueue::begin_push: a push is already in progress");
    if (m_waiting >= m_slots - 1) {   // full: the oldest burst that has not started goes
        int32_t oldest = -1;
        for (int32_t i = 0; i < m_slots; i++)
            if (m_state[i] == WAITING && (oldest < 0 || m_seq[i] < m_seq[oldest]))
                oldest = i;
        if (oldest < 0)
            fatal("BurstQueue::begin_push: full but nothing waits");
        m_state[oldest] = FILLING;
        m_seq[oldest] = -1;
        m_waiting--;
        m_dropped++;
        dropped_waiting = true;
        return oldest;
    }
    for (int32_t i = 0; i < m_slots; i++)
        if (m_state[i] == FREE) {
            m_state[i] = FILLING;
            return i;
        }
    fatal("BurstQueue::begin_push: no free slot");
}

void BurstQueue::commit_push(int32_t slot) {
    if (slot < 0 || slot >= m_slots || m_state[slot] != FILLING)
        fatal("BurstQueue::commit_push: slot is not being filled");
    m_state[slot] = WAITING;
    m_seq[slot] = m_next_seq++;
    m_waiting++;
    m_pushed++;
}

int32_t BurstQueue::take() {
    int32_t oldest = -1;
    for (int32_t i = 0; i < m_slots; i++) {
        if (m_state[i] == DECODING)
            fatal("BurstQueue::take: the previous burst is not released");
        if (m_state[i] == WAITING && (oldest < 0 || m_seq[i] < m_seq[oldest]))
            oldest = i;
    }
    if (oldest < 0)
        return -1;
    m_state[oldest] = DECODING;
    m_waiting--;
    m_taken++;
    return oldest;
}

void BurstQueue::release(int32_t slot) {
    if (slot < 0 || slot >= m_slots || m_state[slot] != DECODING)
        fatal("BurstQueue::release: slot is not in decode");
    m_state[slot] = FREE;
}

}  // namespace modem
