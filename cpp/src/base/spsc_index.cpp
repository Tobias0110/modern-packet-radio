// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "base/spsc_index.h"

#include "base/error_or.h"

namespace modem {

static constexpr int32_t SPSC_MAX_CAPACITY = 1 << 30;

ErrorOr<SpscIndex> SpscIndex::create(int32_t capacity) {
    if (capacity < 1 || capacity > SPSC_MAX_CAPACITY)
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::format("SpscIndex: capacity %d outside 1 .. %d", capacity, SPSC_MAX_CAPACITY)};
    return SpscIndex(capacity);
}

SpscIndex::SpscIndex(int32_t capacity) : m_written(0), m_taken(0), m_capacity(capacity) {}

SpscIndex::SpscIndex(SpscIndex&& other)
    : m_written(other.m_written.load(std::memory_order_relaxed)), m_taken(other.m_taken.load(std::memory_order_relaxed)), m_capacity(other.m_capacity) {}

int32_t SpscIndex::begin_write() const {
    const uint64_t written = m_written.load(std::memory_order_relaxed);   // our own counter
    const uint64_t taken = m_taken.load(std::memory_order_acquire);       // the consumer's: the slots it freed are ours again
    if (written - taken >= static_cast<uint64_t>(m_capacity))
        return -1;
    return static_cast<int32_t>(written % static_cast<uint64_t>(m_capacity));
}

void SpscIndex::commit_write() {
    m_written.store(m_written.load(std::memory_order_relaxed) + 1, std::memory_order_release);
}

int32_t SpscIndex::begin_read() const {
    const uint64_t taken = m_taken.load(std::memory_order_relaxed);        // our own counter
    const uint64_t written = m_written.load(std::memory_order_acquire);    // the producer's: its slot contents are visible up to here
    if (written == taken)
        return -1;
    return static_cast<int32_t>(taken % static_cast<uint64_t>(m_capacity));
}

void SpscIndex::commit_read() {
    m_taken.store(m_taken.load(std::memory_order_relaxed) + 1, std::memory_order_release);
}

int32_t SpscIndex::size() const {
    const uint64_t taken = m_taken.load(std::memory_order_acquire);
    const uint64_t written = m_written.load(std::memory_order_acquire);
    const uint64_t n = written - taken;   // taken was read first, so written is not older than it: never negative; the producer may have run on
    return n > static_cast<uint64_t>(m_capacity) ? m_capacity : static_cast<int32_t>(n);
}

}  // namespace modem
