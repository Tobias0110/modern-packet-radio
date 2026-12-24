// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "transceiver/front_end.h"

#include <string.h>

#include <utility>

#include "base/check.h"
#include "base/string.h"
#include "transceiver/hat_spi.h"

namespace modem {

const char* status_name(FrontEndAction action) {
    switch (action) {
        case FrontEndAction::TX_DRIVER_ON: return "TX_DRIVER_ON";
        case FrontEndAction::PA_ON: return "PA_ON";
        case FrontEndAction::PA_OFF: return "PA_OFF";
        case FrontEndAction::TX_DRIVER_OFF: return "TX_DRIVER_OFF";
    }
    return "UNKNOWN_FRONT_END_ACTION";
}

const char* status_name(FrontEndBackend backend) {
    switch (backend) {
        case FrontEndBackend::RECORDING: return "RECORDING";
        case FrontEndBackend::HAT: return "HAT";
    }
    return "UNKNOWN_FRONT_END_BACKEND";
}

namespace {
// A failure was counted by execute(); the caller has no use for it (shutdown paths).
void discard(ErrorOr<void>&& result) { (void)result.is_error(); }

bool is_off_action(FrontEndAction action) { return action == FrontEndAction::PA_OFF || action == FrontEndAction::TX_DRIVER_OFF; }

// A queued action: due sample and the order of the call (equal due samples run in call order).
struct Pending {
    FrontEndAction action;
    DeviceSample due;
};
}  // namespace

// The HAT back end's parts.
struct FrontEnd::Hat {
    FrontEndOs os;
    HatFrontEndConfig config;
    NonNull<const SeqlockCell<CounterTimeMap>> map;
    HatSpi spi;
    NullableOwnPtr<HatPa> pa;   // null without use_pa
    Pending pending[HAT_PENDING_MAX];
    int32_t n_pending;
    FrontEndStats stats;
    FrontEndTiming ring[HAT_TIMING_RING];
    int32_t ring_next;    // the slot the next entry goes to
    int32_t ring_count;
    bool driver_on;

    Hat(const HatFrontEndConfig& c, const FrontEndOs& o, NonNull<const SeqlockCell<CounterTimeMap>> m, HatSpi&& s)
        : os(o), config(c), map(m), spi(std::move(s)), pa(), n_pending(0), stats{}, ring{}, ring_next(0), ring_count(0), driver_on(false) {}
    Hat(Hat&& other) = default;

    // The CLOCK_MONOTONIC time of a due sample; `valid` false when the mapping was never published (the caller acts at once).
    int64_t due_ns(DeviceSample due, bool& valid) const {
        const CounterTimeMap m = map->read().value;
        valid = m.valid();
        return valid ? counter_to_mono_ns(m, config.device_rate, due) : 0;
    }

    // One action, timed. Never throws away a failure: it is counted and returned.
    ErrorOr<void> execute(FrontEndAction action, DeviceSample due) {
        bool valid = false;
        const int64_t planned = due_ns(due, valid);
        const int64_t start = os.now_ns();
        ErrorOr<void> result = run(action);
        const int64_t end = os.now_ns();
        FrontEndTiming t{};
        t.action = action;
        t.due = due;
        t.due_ns = valid ? planned : start;
        t.start_ns = start;
        t.end_ns = end;
        t.failed = result.is_error();
        t.error = t.failed ? result.error().code() : ErrorCode::OUT_OF_MEMORY;
        record(t, action == FrontEndAction::TX_DRIVER_ON || action == FrontEndAction::TX_DRIVER_OFF);
        return result;
    }

    ErrorOr<void> run(FrontEndAction action) {
        switch (action) {
            case FrontEndAction::TX_DRIVER_ON:
            case FrontEndAction::TX_DRIVER_OFF: {
                const bool on = action == FrontEndAction::TX_DRIVER_ON;
                stats.spi_writes++;
                ErrorOr<void> written = spi.write_mode(on);
                if (written.is_error())
                    return written.release_error();
                driver_on = on;
                return ErrorOr<void>();
            }
            case FrontEndAction::PA_ON:
            case FrontEndAction::PA_OFF: {
                if (pa.is_null()) {
                    stats.refused++;
                    return Error{ErrorCode::NOT_SUPPORTED, String::from_literal("FrontEnd HAT: PA action without PA control (use_pa is false)")};
                }
                const NonNull<HatPa> p = pa.get();
                if (action == FrontEndAction::PA_ON) {
                    stats.pa_operations++;
                    return p->tx_on();
                }
                if (p->state() != PaState::TX_ON)
                    return ErrorOr<void>();   // already off (a shutdown flush without a PA_ON): nothing to do
                stats.pa_operations++;
                return p->tx_off();
            }
        }
        return ErrorOr<void>();
    }

    void record(const FrontEndTiming& t, bool is_spi) {
        const int64_t block = t.end_ns - t.start_ns;
        const int64_t late = t.start_ns - t.due_ns;
        stats.executed++;
        if (t.failed)
            stats.failed++;
        if (t.due_ns == t.start_ns && !map->read().value.valid())
            stats.unmapped++;
        if (late > 0)
            stats.late_actions++;
        if (late > stats.max_lateness_ns)
            stats.max_lateness_ns = late;
        stats.total_lateness_ns += late;
        if (block > stats.max_block_ns)
            stats.max_block_ns = block;
        stats.total_block_ns += block;
        if (is_spi) {
            if (block > stats.max_spi_block_ns)
                stats.max_spi_block_ns = block;
            stats.total_spi_block_ns += block;
        }
        ring[ring_next] = t;
        ring_next = (ring_next + 1) % HAT_TIMING_RING;
        if (ring_count < HAT_TIMING_RING)
            ring_count++;
    }

    void pop_front() {
        for (int32_t i = 1; i < n_pending; i++)
            pending[i - 1] = pending[i];
        n_pending--;
    }
};

FrontEnd::FrontEnd(FrontEndBackend backend, Buffer<FrontEndRecord>&& log) : m_backend(backend), m_log(std::move(log)), m_logged(0), m_lost(0), m_hat() {}

FrontEnd::FrontEnd(FrontEnd&& other)
    : m_backend(other.m_backend), m_log(std::move(other.m_log)), m_logged(other.m_logged), m_lost(other.m_lost), m_hat(std::move(other.m_hat)) {}

FrontEnd::~FrontEnd() {
    if (m_hat.is_null())
        return;
    // the way out (moved-from objects have no HAT part): PA off first (GPIO22 low, read back), the driver bit off, then the GPIO lines are released by ~HatPa
    flush();
    const NonNull<Hat> h = m_hat.get();
    if (!h->pa.is_null() && h->pa.get()->state() == PaState::TX_ON)
        discard(h->pa.get()->tx_off());
    if (h->driver_on)
        discard(h->execute(FrontEndAction::TX_DRIVER_OFF, DeviceSample(0)));
}

ErrorOr<FrontEnd> FrontEnd::create(FrontEndBackend backend, int32_t log_capacity) {
    if (backend != FrontEndBackend::RECORDING)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::from_literal("FrontEnd: only the recording back end is created without a configuration (create_hat)")};
    if (log_capacity < 1)
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::from_literal("FrontEnd: log_capacity must be positive")};
    auto log = TRY(Buffer<FrontEndRecord>::create(log_capacity));
    return FrontEnd(backend, std::move(log));
}

ErrorOr<FrontEnd> FrontEnd::create_hat(const HatFrontEndConfig& config, const FrontEndOs& os, NonNull<const SeqlockCell<CounterTimeMap>> map, int32_t log_capacity) {
    if (log_capacity < 1)
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::from_literal("FrontEnd: log_capacity must be positive")};
    if (config.device_rate < 1)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::from_literal("FrontEnd HAT: device_rate must be positive")};
    if (config.spi_path[0] == 0 || (config.use_pa && config.gpio_path[0] == 0))
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::from_literal("FrontEnd HAT: the SPI path (and the GPIO path with use_pa) is required")};
    auto log = TRY(Buffer<FrontEndRecord>::create(log_capacity));
    HatSpi spi = TRY(HatSpi::create(os, config.spi_path, config.spi_speed_hz, config.allow_tx));
    const uint8_t mode = TRY(spi.read(SX1255_REG_MODE));
    if (mode != SX1255_MODE_DRIVER_OFF && mode != SX1255_MODE_DRIVER_ON)
        return Error{ErrorCode::CALL_ORDER, String::format("FrontEnd HAT: MODE reads 0x%02X, expected 0x07 or 0x0F (the chip's TX side is not configured)", mode)};
    if (mode == SX1255_MODE_DRIVER_ON)
        TRY(spi.write_mode(false));   // a leftover driver bit: off
    auto hat = TRY(OwnPtr<Hat>::create_from(Hat(config, os, map, std::move(spi))));
    FrontEnd front(FrontEndBackend::HAT, std::move(log));
    front.m_hat.set(std::move(hat));
    if (config.use_pa) {
        HatPa pa = TRY(HatPa::create(os, config.gpio_path));
        TRY(pa.hold_rx());   // GPIO23 low first, GPIO22 low (both read back); a failure leaves the lines to ~HatPa
        auto pa_owner = TRY(OwnPtr<HatPa>::create_from(std::move(pa)));
        front.m_hat.get()->pa.set(std::move(pa_owner));
    }
    return front;
}

void FrontEnd::log_record(FrontEndAction action, DeviceSample due) {
    if (m_logged < m_log.size())
        m_log[m_logged++] = FrontEndRecord{action, due};
    else
        m_lost++;
}

void FrontEnd::perform(FrontEndAction action, DeviceSample due) {
    switch (m_backend) {
        case FrontEndBackend::RECORDING:
            log_record(action, due);
            return;
        case FrontEndBackend::HAT: {
            log_record(action, due);
            const NonNull<Hat> h = m_hat.get();
            if (h->n_pending == HAT_PENDING_MAX) {   // never expected (one burst on the air and one waiting: at most 4 + 4): run the oldest now rather than lose an OFF
                h->stats.pending_overflow++;
                discard(h->execute(h->pending[0].action, h->pending[0].due));
                h->pop_front();
            }
            int32_t at = h->n_pending;   // sorted insert: after every action that is due at or before `due`
            while (at > 0 && h->pending[at - 1].due > due)
                at--;
            for (int32_t i = h->n_pending; i > at; i--)
                h->pending[i] = h->pending[i - 1];
            h->pending[at] = Pending{action, due};
            h->n_pending++;
            return;
        }
    }
}

int64_t FrontEnd::next_due_mono_ns() {
    if (m_hat.is_null())
        return INT64_MAX;
    const NonNull<Hat> h = m_hat.get();
    if (h->n_pending == 0)
        return INT64_MAX;
    bool valid = false;
    const int64_t t = h->due_ns(h->pending[0].due, valid);
    return valid ? t : h->os.now_ns();
}

FrontEndRunResult FrontEnd::run_due() {
    FrontEndRunResult result{0, 0, ErrorCode::OUT_OF_MEMORY};
    if (m_hat.is_null())
        return result;
    const NonNull<Hat> h = m_hat.get();
    while (h->n_pending > 0) {
        bool valid = false;
        const int64_t planned = h->due_ns(h->pending[0].due, valid);
        if (valid && planned > h->os.now_ns())
            break;
        const Pending next = h->pending[0];
        h->pop_front();
        ErrorOr<void> done = h->execute(next.action, next.due);
        result.executed++;
        if (done.is_error()) {
            if (result.failed == 0)
                result.first_error = done.error().code();
            result.failed++;
        }
    }
    return result;
}

FrontEndRunResult FrontEnd::flush() {
    FrontEndRunResult result{0, 0, ErrorCode::OUT_OF_MEMORY};
    if (m_hat.is_null())
        return result;
    const NonNull<Hat> h = m_hat.get();
    while (h->n_pending > 0) {
        const Pending next = h->pending[0];
        h->pop_front();
        if (!is_off_action(next.action)) {
            h->stats.flushed_on_dropped++;
            continue;
        }
        ErrorOr<void> done = h->execute(next.action, next.due);
        result.executed++;
        if (done.is_error()) {
            if (result.failed == 0)
                result.first_error = done.error().code();
            result.failed++;
        }
    }
    return result;
}

int32_t FrontEnd::pending() const { return m_hat.is_null() ? 0 : m_hat.get()->n_pending; }

const FrontEndStats& FrontEnd::stats() const {
    static const FrontEndStats ZERO{};
    return m_hat.is_null() ? ZERO : m_hat.get()->stats;
}

int32_t FrontEnd::timing_count() const { return m_hat.is_null() ? 0 : m_hat.get()->ring_count; }

FrontEndTiming FrontEnd::timing(int32_t index) const {
    if (index < 0 || index >= timing_count())
        fatal("FrontEnd::timing: index outside the ring");
    const NonNull<Hat> h = m_hat.get();
    const int32_t oldest = h->ring_count < HAT_TIMING_RING ? 0 : h->ring_next;
    return h->ring[(oldest + index) % HAT_TIMING_RING];
}

bool FrontEnd::driver_on() const { return !m_hat.is_null() && m_hat.get()->driver_on; }

PaState FrontEnd::pa_state() const {
    if (m_hat.is_null() || m_hat.get()->pa.is_null())
        return PaState::IDLE;
    return m_hat.get()->pa.get()->state();
}

FrontEndRecord FrontEnd::record(int32_t index) const {
    if (index < 0 || index >= m_logged)
        fatal("FrontEnd::record: index outside the log");
    return m_log[index];
}

}  // namespace modem
