// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The front end of the BurstTransceiver layer: what has to be switched around a transmission (the SX1255's TX driver bit, the PA stage), with the
// times at which it is due (burst-transceiver-design.md part 7, requirement 2; reply-20261217.md section 3: one class with a closed enum of back ends and
// a `switch`, no interface). Task 0096 has the RECORDING back end only: every action is logged as (action, due sample) and nothing is performed; the
// hardware back end (SPI and the PA control state machine) comes with step 2. The log is what the tests read to check the sequence and the lead times.
// Task 0097 E.1 adds the HAT back end (hardware): the SX1255's TX driver bit through SPI (hat_spi.h) and the HAT's PA control through the GPIO character device with the
// state machine of tools/hat_pa.py (hat_pa.h), at the device sample at which each action is due. perform() does not wait: it queues the action sorted by its due
// sample (and logs it like the RECORDING back end, so a test can read both); the TX thread sleeps until next_due_mono_ns() and calls run_due(), which executes every
// action whose time has come, converting the due sample to CLOCK_MONOTONIC with the I/O thread's published mapping (counter_time_map.h: error at most one I2S period).
// Each executed action is timed (start, end, lateness against its due time); the last N are kept in a ring and the counters keep the maxima and totals. shutdown paths:
// flush() executes the OFF actions at once and drops the ON actions that were not yet due. TX bits are refused unless the configuration allows them (allow_tx).
// One owner (the TX thread); not thread safe.
#ifndef MODEM_TRANSCEIVER_FRONT_END_H
#define MODEM_TRANSCEIVER_FRONT_END_H

#include <cstdint>

#include "base/buffer.h"
#include "base/closed_types.h"
#include "base/pointers.h"
#include "base/seqlock_cell.h"
#include "forward.h"
#include "transceiver/counter_time_map.h"
#include "transceiver/front_end_os.h"
#include "transceiver/hat_pa.h"
#include "transceiver/sample_io.h"

namespace modem {

enum class FrontEndBackend : uint8_t { RECORDING, HAT };
const char* status_name(FrontEndBackend backend);

enum class FrontEndAction : uint8_t { TX_DRIVER_ON, PA_ON, PA_OFF, TX_DRIVER_OFF };
const char* status_name(FrontEndAction action);

struct FrontEndRecord {
    FrontEndAction action;
    DeviceSample due;       // the device sample at which the action has to take place
};

// The HAT back end's configuration (paths are fixed buffers: a configuration is copied around; set_io_path()).
struct HatFrontEndConfig {
    char spi_path[IO_PATH_MAX] = {};     // e.g. /dev/spidev0.0
    char gpio_path[IO_PATH_MAX] = {};    // e.g. /dev/gpiochip0 (used when use_pa)
    uint32_t spi_speed_hz = 1000000;     // as tools/sx1255_ctl.py
    int32_t device_rate = 0;             // samples per second of the device counter (the mapping's extrapolation); at least 1
    bool allow_tx = false;               // the TX bits of the mode register: refused unless true (tools/sx1255_ctl.py --allow-tx)
    bool use_pa = true;                  // PA control through GPIO22 / 23; false: SPI only, PA_ON / PA_OFF are refused (counted)
};

// The timing of one executed action (HAT back end). lateness = start_ns - due_ns (the action runs when its time has come, so it is not negative; 0 when the mapping
// was not valid yet); the block time is end_ns - start_ns.
struct FrontEndTiming {
    FrontEndAction action;
    ErrorCode error;        // meaningful when failed
    bool failed;
    DeviceSample due;
    int64_t due_ns;
    int64_t start_ns;
    int64_t end_ns;
};

struct FrontEndStats {
    int64_t executed;           // actions carried out (also failed ones)
    int64_t failed;             // actions that returned an Error (the front end goes on; the caller posts an ERROR event from run_due()'s result)
    int64_t refused;            // PA actions without a PA, and the like (counted in failed too)
    int64_t spi_writes;         // mode-register writes issued
    int64_t pa_operations;      // GPIO22 transitions issued
    int64_t unmapped;           // actions executed at once because the counter-time mapping was not valid
    int64_t late_actions;       // started after their due time by more than 0 ns
    int64_t max_lateness_ns;
    int64_t total_lateness_ns;
    int64_t max_block_ns;       // longest action (SPI write or GPIO transition with its read-backs)
    int64_t total_block_ns;
    int64_t max_spi_block_ns;   // longest mode-register write (the number of the SPI timing measurement)
    int64_t total_spi_block_ns;
    int64_t pending_overflow;   // actions executed early because the pending list was full (never expected)
    int64_t flushed_on_dropped; // ON actions dropped by flush()
};

// What one run_due() / flush() call did.
struct FrontEndRunResult {
    int32_t executed;
    int32_t failed;
    ErrorCode first_error;   // of the first failed action; meaningful when failed > 0
};

class FrontEnd {
public:
    // The recording back end. log_capacity: records kept (the first ones; later ones are counted in lost()). Errors: capacity below 1 (SIZE_OUT_OF_RANGE); the HAT back end
    // (ARGUMENT_OUT_OF_RANGE: it needs create_hat()); out of memory.
    static ErrorOr<FrontEnd> create(FrontEndBackend backend, int32_t log_capacity);
    // The HAT back end: opens the SPI device and checks the chip's mode register (MODE reads 0x07 or 0x0F, i.e. the TX side is configured; a leftover 0x0F is written back to
    // 0x07), opens the GPIO device and holds the PA lines in the state RX_HELD (use_pa). `map` is the I/O thread's published mapping and outlives the front end. `os`: the
    // product's front_end_os_real() or a test's fake. Errors: log capacity below 1 (SIZE_OUT_OF_RANGE), device_rate below 1 or an empty path (ARGUMENT_OUT_OF_RANGE), allow_tx
    // false (NOT_SUPPORTED), a failed open / ioctl (SYSTEM_CALL_FAILED), a mode register that is not 0x07 / 0x0F (CALL_ORDER: the chip is not configured for TX), out of memory.
    static ErrorOr<FrontEnd> create_hat(const HatFrontEndConfig& config, const FrontEndOs& os, NonNull<const SeqlockCell<CounterTimeMap>> map, int32_t log_capacity);
    ~FrontEnd();   // the HAT back end: PA off, GPIO lines released in order (GPIO22 low first); the driver bit is written off when it was on
    FrontEnd(FrontEnd&& other);
    FrontEnd(const FrontEnd&) = delete;
    FrontEnd& operator=(const FrontEnd&) = delete;
    FrontEnd& operator=(FrontEnd&&) = delete;

    // `action` is due at `due`. RECORDING logs it. HAT: logs it and queues it (at most HAT_PENDING_MAX waiting, sorted by due sample, equal due samples in call order);
    // nothing is carried out until run_due() / flush().
    void perform(FrontEndAction action, DeviceSample due);

    // ---- HAT back end (the TX thread; RECORDING: run_due() / flush() do nothing and next_due_mono_ns() is INT64_MAX)
    static constexpr int32_t HAT_PENDING_MAX = 16;
    static constexpr int32_t HAT_TIMING_RING = 64;
    // The CLOCK_MONOTONIC time at which the earliest queued action is due (INT64_MAX when none; the current time when the mapping is not valid yet).
    int64_t next_due_mono_ns();
    // Carries out, in order, every queued action whose due time has come. Never waits. A failed action is counted and the rest still run.
    FrontEndRunResult run_due();
    // Shutdown / abort: every queued OFF action (PA_OFF, TX_DRIVER_OFF) is carried out now; every queued ON action is dropped.
    FrontEndRunResult flush();
    int32_t pending() const;
    const FrontEndStats& stats() const;     // HAT: the counters; RECORDING: all zero
    int32_t timing_count() const;           // entries of the ring: at most HAT_TIMING_RING
    FrontEndTiming timing(int32_t index) const;   // 0 = the oldest kept, timing_count() - 1 = the newest; an index outside aborts (fatal)
    bool driver_on() const;                 // the mode register state the front end wrote last (false for RECORDING)
    PaState pa_state() const;               // the PA state machine (IDLE when the back end has none)

    FrontEndBackend backend() const { return m_backend; }
    int32_t logged() const { return m_logged; }
    int64_t lost() const { return m_lost; }
    FrontEndRecord record(int32_t index) const;   // 0 .. logged() - 1; an index outside aborts (fatal)

private:
    FrontEnd(FrontEndBackend backend, Buffer<FrontEndRecord>&& log);
    void log_record(FrontEndAction action, DeviceSample due);

    FrontEndBackend m_backend;
    Buffer<FrontEndRecord> m_log;
    int32_t m_logged;
    int64_t m_lost;
    struct Hat;                       // the HAT back end's parts (defined in front_end.cpp)
    NullableOwnPtr<Hat> m_hat;   // null for RECORDING
};

}  // namespace modem

#endif
