// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The two sample rings between the I/O back end and the RX and TX paths (task 0096 A; burst-transceiver-design.md part 3). Capacities are in
// complex samples; no allocation after create(), never block, no lock; positions are 64-bit counters stored by one thread each with acquire /
// release ordering (no fences; TSan-clean).
//   * RxRing: a plain SPSC ring of device samples. The producer (the I/O back end) writes all of a block or nothing, the consumer (the RX stage)
//     reads what is there.
//   * TxRing: the TX stream by absolute device-sample position. The TX path places a burst (or an ACK) at the position where it must go out; the
//     ring zero-fills the gap to what was placed before (a gap is silence); the I/O back end (the consumer) reads the stream in blocks from the read
//     position on, silence where nothing was placed. In worker mode the read position is counter + tx_lead (sample_io.h): `BEFORE_READ_POSITION` ("too late") means
//     "before counter + tx_lead", the last start from which the device can still play the sample at the instant of its position. One producer thread (place) and one consumer thread (read, skip_to). skip_to is the step mode's
//     clock: the consumer side moves the read position forward without delivering samples.
#ifndef MODEM_TRANSCEIVER_SAMPLE_RING_H
#define MODEM_TRANSCEIVER_SAMPLE_RING_H

#include <atomic>
#include <complex>
#include <cstdint>
#include <utility>

#include "base/buffer.h"
#include "forward.h"

namespace modem {

class RxRing {
public:
    // Errors: capacity below 1 (SIZE_OUT_OF_RANGE), out of memory.
    static ErrorOr<RxRing> create(int32_t capacity);

    // Moves the counters over: set-up only.
    RxRing(RxRing&& other);
    RxRing(const RxRing&) = delete;
    RxRing& operator=(const RxRing&) = delete;
    RxRing& operator=(RxRing&&) = delete;

    // Producer. Writes all of `samples` or nothing; returns the number written (samples.size()) or 0 when it does not fit (the caller counts the loss).
    int32_t write(Span<const std::complex<float>> samples);
    // Consumer. Copies what is available, up to out.size(); returns the number copied.
    int32_t read(Span<std::complex<float>> out);
    // Samples written and not yet read (a snapshot, readable from both sides).
    int64_t available() const;
    int32_t capacity() const { return static_cast<int32_t>(m_samples.size()); }

private:
    explicit RxRing(Buffer<std::complex<float>>&& samples);

    Buffer<std::complex<float>> m_samples;
    alignas(64) std::atomic<int64_t> m_written;   // samples ever written; stored by the producer
    alignas(64) std::atomic<int64_t> m_read;      // samples ever read; stored by the consumer
};

// What place() did. Nothing is written for any status but PLACED.
enum class TxPlaceStatus : uint8_t {
    PLACED,
    BEFORE_READ_POSITION,   // the first sample is before the consumer's read position: it has gone out already (too late)
    OVERLAPS_PLACED,        // the first sample is before the end of what was placed earlier
    BEYOND_CAPACITY,        // the end is more than `capacity` samples ahead of the read position
};
const char* status_name(TxPlaceStatus status);
bool status_succeeded(TxPlaceStatus status);

class TxRing {
public:
    // The read position starts at `first`, or at sample 0 of the device counter. Errors: capacity below 1, out of memory.
    static ErrorOr<TxRing> create(int32_t capacity, DeviceSample first);
    static ErrorOr<TxRing> create(int32_t capacity);

    // Moves the counters over: set-up only.
    TxRing(TxRing&& other);
    TxRing(const TxRing&) = delete;
    TxRing& operator=(const TxRing&) = delete;
    TxRing& operator=(TxRing&&) = delete;

    // Producer. Puts `samples` at the absolute position `start` (the first sample's position) and zero-fills the gap between placed_end() and `start`.
    // Refused with the status, nothing written, when start < read_position() (BEFORE_READ_POSITION), start < placed_end() (OVERLAPS_PLACED; checked
    // after the first), or start + samples.size() - read_position() > capacity (BEYOND_CAPACITY). An empty `samples` is PLACED and changes nothing.
    TxPlaceStatus place(DeviceSample start, Span<const std::complex<float>> samples);
    // Consumer. Fills `out` from the read position on (silence where nothing was placed) and advances the read position by out.size().
    void read(Span<std::complex<float>> out);
    // Consumer (step mode). Moves the read position forward to `position` without delivering samples; a position at or behind the read position
    // changes nothing. Must not run at the same time as place() on the same ring (the step-mode caller serialises its two calls). The skipped region
    // needs no clearing here: place() writes every position it makes valid, gaps included, and read() delivers silence beyond placed_end().
    void skip_to(DeviceSample position);

    DeviceSample read_position() const;   // the position of the next sample read() delivers
    DeviceSample placed_end() const;      // one past the last placed sample, never before read_position() (nothing earlier can be placed any more)
    int32_t capacity() const { return static_cast<int32_t>(m_samples.size()); }

private:
    TxRing(Buffer<std::complex<float>>&& samples, int64_t first);

    Buffer<std::complex<float>> m_samples;
    alignas(64) std::atomic<int64_t> m_placed_end;   // stored by the producer (the stored value may lie behind the read position)
    alignas(64) std::atomic<int64_t> m_read;         // stored by the consumer
};

}  // namespace modem

#endif
