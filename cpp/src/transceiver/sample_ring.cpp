// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "transceiver/sample_ring.h"

#include <cstring>

#include "base/closed_types.h"
#include "base/error_or.h"
#include "base/span.h"

namespace modem {

namespace {

using Cf = std::complex<float>;

// Copies `count` samples into the ring storage at the absolute position `position` (modulo the capacity), wrapping once at most.
void copy_in(Buffer<Cf>& ring, int64_t position, const Cf* source, int64_t count) {
    const int64_t capacity = ring.size();
    const int64_t at = position % capacity;
    const int64_t first = count < capacity - at ? count : capacity - at;
    memcpy(static_cast<void*>(ring.data() + at), source, static_cast<size_t>(first) * sizeof(Cf));
    if (first < count)
        memcpy(static_cast<void*>(ring.data()), source + first, static_cast<size_t>(count - first) * sizeof(Cf));
}

void copy_out(const Buffer<Cf>& ring, int64_t position, Cf* target, int64_t count) {
    const int64_t capacity = ring.size();
    const int64_t at = position % capacity;
    const int64_t first = count < capacity - at ? count : capacity - at;
    memcpy(static_cast<void*>(target), ring.data() + at, static_cast<size_t>(first) * sizeof(Cf));
    if (first < count)
        memcpy(static_cast<void*>(target + first), ring.data(), static_cast<size_t>(count - first) * sizeof(Cf));
}

void zero_in(Buffer<Cf>& ring, int64_t position, int64_t count) {
    const int64_t capacity = ring.size();
    const int64_t at = position % capacity;
    const int64_t first = count < capacity - at ? count : capacity - at;
    memset(static_cast<void*>(ring.data() + at), 0, static_cast<size_t>(first) * sizeof(Cf));
    if (first < count)
        memset(static_cast<void*>(ring.data()), 0, static_cast<size_t>(count - first) * sizeof(Cf));
}

}  // namespace

// ---- RxRing

ErrorOr<RxRing> RxRing::create(int32_t capacity) {
    if (capacity < 1)
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::format("RxRing: capacity %d below 1", capacity)};
    Buffer<Cf> samples = TRY(Buffer<Cf>::create(capacity));
    return RxRing(std::move(samples));
}

RxRing::RxRing(Buffer<Cf>&& samples) : m_samples(std::move(samples)), m_written(0), m_read(0) {}

RxRing::RxRing(RxRing&& other)
    : m_samples(std::move(other.m_samples)),
      m_written(other.m_written.load(std::memory_order_relaxed)),
      m_read(other.m_read.load(std::memory_order_relaxed)) {}

int32_t RxRing::write(Span<const Cf> samples) {
    const int64_t count = samples.size();
    const int64_t written = m_written.load(std::memory_order_relaxed);
    const int64_t read = m_read.load(std::memory_order_acquire);
    if (count == 0 || count > m_samples.size() - (written - read))
        return 0;
    copy_in(m_samples, written, samples.data(), count);
    m_written.store(written + count, std::memory_order_release);
    return static_cast<int32_t>(count);
}

int32_t RxRing::read(Span<Cf> out) {
    const int64_t read = m_read.load(std::memory_order_relaxed);
    const int64_t written = m_written.load(std::memory_order_acquire);
    const int64_t available = written - read;
    const int64_t count = available < out.size() ? available : out.size();
    if (count <= 0)
        return 0;
    copy_out(m_samples, read, out.data(), count);
    m_read.store(read + count, std::memory_order_release);
    return static_cast<int32_t>(count);
}

int64_t RxRing::available() const {
    const int64_t read = m_read.load(std::memory_order_acquire);
    const int64_t written = m_written.load(std::memory_order_acquire);
    const int64_t n = written - read;
    return n < 0 ? 0 : (n > m_samples.size() ? m_samples.size() : n);
}

// ---- TxRing

const char* status_name(TxPlaceStatus status) {
    switch (status) {
    case TxPlaceStatus::PLACED: return "PLACED";
    case TxPlaceStatus::BEFORE_READ_POSITION: return "BEFORE_READ_POSITION";
    case TxPlaceStatus::OVERLAPS_PLACED: return "OVERLAPS_PLACED";
    case TxPlaceStatus::BEYOND_CAPACITY: return "BEYOND_CAPACITY";
    }
    return "UNKNOWN_TX_PLACE_STATUS";
}

bool status_succeeded(TxPlaceStatus status) { return status == TxPlaceStatus::PLACED; }

ErrorOr<TxRing> TxRing::create(int32_t capacity, DeviceSample first) {
    if (capacity < 1)
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::format("TxRing: capacity %d below 1", capacity)};
    Buffer<Cf> samples = TRY(Buffer<Cf>::create(capacity));
    return TxRing(std::move(samples), first.index());
}

ErrorOr<TxRing> TxRing::create(int32_t capacity) { return create(capacity, DeviceSample(0)); }

TxRing::TxRing(Buffer<Cf>&& samples, int64_t first) : m_samples(std::move(samples)), m_placed_end(first), m_read(first) {}

TxRing::TxRing(TxRing&& other)
    : m_samples(std::move(other.m_samples)),
      m_placed_end(other.m_placed_end.load(std::memory_order_relaxed)),
      m_read(other.m_read.load(std::memory_order_relaxed)) {}

TxPlaceStatus TxRing::place(DeviceSample start, Span<const Cf> samples) {
    const int64_t read = m_read.load(std::memory_order_acquire);
    const int64_t stored_end = m_placed_end.load(std::memory_order_relaxed);   // our own
    const int64_t end = stored_end > read ? stored_end : read;
    const int64_t first = start.index();
    const int64_t count = samples.size();
    if (count == 0)
        return TxPlaceStatus::PLACED;
    if (first < read)
        return TxPlaceStatus::BEFORE_READ_POSITION;
    if (first < end)
        return TxPlaceStatus::OVERLAPS_PLACED;
    if (first + count - read > m_samples.size())
        return TxPlaceStatus::BEYOND_CAPACITY;
    // The consumer reads only below the published end, so nothing it reads is touched here (a consumer that moved on after the check above only
    // makes these samples late: they are never delivered).
    if (first > end)
        zero_in(m_samples, end, first - end);
    copy_in(m_samples, first, samples.data(), count);
    m_placed_end.store(first + count, std::memory_order_release);
    return TxPlaceStatus::PLACED;
}

void TxRing::read(Span<Cf> out) {
    const int64_t read = m_read.load(std::memory_order_relaxed);
    const int64_t placed_end = m_placed_end.load(std::memory_order_acquire);
    const int64_t count = out.size();
    int64_t valid = placed_end - read;
    valid = valid < 0 ? 0 : (valid > count ? count : valid);
    if (valid > 0)
        copy_out(m_samples, read, out.data(), valid);
    if (valid < count)
        memset(static_cast<void*>(out.data() + valid), 0, static_cast<size_t>(count - valid) * sizeof(Cf));
    m_read.store(read + count, std::memory_order_release);
}

void TxRing::skip_to(DeviceSample position) {
    const int64_t read = m_read.load(std::memory_order_relaxed);
    if (position.index() > read)
        m_read.store(position.index(), std::memory_order_release);
}

DeviceSample TxRing::read_position() const { return DeviceSample(m_read.load(std::memory_order_acquire)); }

DeviceSample TxRing::placed_end() const {
    const int64_t read = m_read.load(std::memory_order_acquire);
    const int64_t end = m_placed_end.load(std::memory_order_acquire);
    return DeviceSample(end > read ? end : read);
}

}  // namespace modem
