// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "transceiver/result_slots.h"

#include <utility>

#include "base/check.h"
#include "base/error_or.h"
#include "base/string.h"

namespace modem {

namespace {
constexpr uint8_t SLOT_FREE = 0;
constexpr uint8_t SLOT_FILLING = 1;
constexpr uint8_t SLOT_READY = 2;
}  // namespace

ResultSlots::State::State() : full(0) {
    for (int32_t i = 0; i < RESULT_SLOTS_MAX; i++)
        slot[i].store(SLOT_FREE, std::memory_order_relaxed);
}

ResultSlots::State::State(State&& other) : full(other.full.load(std::memory_order_relaxed)) {
    for (int32_t i = 0; i < RESULT_SLOTS_MAX; i++)
        slot[i].store(other.slot[i].load(std::memory_order_relaxed), std::memory_order_relaxed);
}

ResultSlots::ResultSlots(int32_t n_slots, Buffer<uint8_t>&& bytes, OwnPtr<State>&& state) : m_n_slots(n_slots), m_bytes(std::move(bytes)), m_state(std::move(state)) {}

ResultSlots::ResultSlots(ResultSlots&& other) : m_n_slots(other.m_n_slots), m_bytes(std::move(other.m_bytes)), m_state(std::move(other.m_state)) {}

ErrorOr<ResultSlots> ResultSlots::create(int32_t n_slots) {
    if (n_slots < 1 || n_slots > RESULT_SLOTS_MAX)
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::format("result slots: %d slots outside 1 .. %d", n_slots, RESULT_SLOTS_MAX)};
    Buffer<uint8_t> bytes = TRY(Buffer<uint8_t>::create(static_cast<ptrdiff_t>(n_slots) * MAX_USER_BYTES));
    OwnPtr<State> state = TRY(OwnPtr<State>::create_from(State()));
    return ResultSlots(n_slots, std::move(bytes), std::move(state));
}

int32_t ResultSlots::acquire() {
    for (int32_t i = 0; i < m_n_slots; i++) {
        if (m_state->slot[i].load(std::memory_order_acquire) == SLOT_FREE) {
            m_state->slot[i].store(SLOT_FILLING, std::memory_order_relaxed);
            return i;
        }
    }
    m_state->full.fetch_add(1, std::memory_order_relaxed);
    return -1;
}

Span<uint8_t> ResultSlots::writable(int32_t slot) {
    if (slot < 0 || slot >= m_n_slots)
        fatal("ResultSlots::writable: slot out of range");
    MODULE_ASSERT(m_state->slot[slot].load(std::memory_order_relaxed) == SLOT_FILLING, "ResultSlots::writable: slot is not FILLING");
    return m_bytes.span().slice(static_cast<ptrdiff_t>(slot) * MAX_USER_BYTES, MAX_USER_BYTES);
}

void ResultSlots::publish(int32_t slot) {
    if (slot < 0 || slot >= m_n_slots)
        fatal("ResultSlots::publish: slot out of range");
    MODULE_ASSERT(m_state->slot[slot].load(std::memory_order_relaxed) == SLOT_FILLING, "ResultSlots::publish: slot is not FILLING");
    m_state->slot[slot].store(SLOT_READY, std::memory_order_release);
}

Span<const uint8_t> ResultSlots::view(int32_t slot, int32_t n) const {
    if (slot < 0 || slot >= m_n_slots || n < 0 || n > MAX_USER_BYTES)
        fatal("ResultSlots::view: slot or length out of range");
    MODULE_ASSERT(m_state->slot[slot].load(std::memory_order_acquire) == SLOT_READY, "ResultSlots::view: slot is not READY");
    return m_bytes.const_span().slice(static_cast<ptrdiff_t>(slot) * MAX_USER_BYTES, n);
}

void ResultSlots::release(int32_t slot) {
    if (slot < 0 || slot >= m_n_slots)
        fatal("ResultSlots::release: slot out of range");
    MODULE_ASSERT(m_state->slot[slot].load(std::memory_order_acquire) == SLOT_READY, "ResultSlots::release: slot is not READY");
    m_state->slot[slot].store(SLOT_FREE, std::memory_order_release);
}

int32_t ResultSlots::free_slots() const {
    int32_t n = 0;
    for (int32_t i = 0; i < m_n_slots; i++)
        if (m_state->slot[i].load(std::memory_order_acquire) == SLOT_FREE)
            n++;
    return n;
}

int64_t ResultSlots::full() const { return m_state->full.load(std::memory_order_relaxed); }

}  // namespace modem
