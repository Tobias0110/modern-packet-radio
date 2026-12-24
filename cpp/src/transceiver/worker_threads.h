// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The four threads of worker mode (task 0097 C.1; burst-transceiver-design.md part 2, threading-model.md 2, 2c, 2d; style guide 7.2): I/O, TX, decode worker and the
// RX core thread. The threads are drivers, not logic: each calls the `service()` / `process_block()` of its stage in a loop (the same code step mode calls), and
// nothing else. Placement (core, scheduling class, priority per thread) is CONFIGURATION: it is checked at creation (check_placement), and an operating system
// that refuses it (no permission for SCHED_FIFO, a core that does not exist, no right to lock memory) is an Error from the start call, never a silent
// fallback. `INHERIT` with core -1 is the stated placement "none" of the tests on a PC (the thread inherits the creator's class and affinity); it is a value of
// the configuration, not a fallback.
// The facade starts and stops the threads one by one in the order of design part 2 (start: decode worker, RX, TX, I/O last; stop in its own order): start() and
// stop() of one thread here, the order there. The POSIX threads (pthread, needed for pinning and priority) are created with their placement in the attribute, so
// a refusal comes back from pthread_create and no thread runs half placed.
// Loops: no thread blocks on anything but its own wake-up. I/O: FILE or ALSA back end period after period (ALSA waits with a time-out inside service()). RX: a block when the RX ring holds one, else a sleep of
// idle_sleep_us (a polling wake-up: the ring is lock free and the decode queue's priority-inheritance mutex is the ONE lock of the layer, so there is no condition
// variable for the rings; the polling period is added to the latency of a result, at most idle_sleep_us). TX: service(counter), then the front end's actions that are due
// (HAT back end: TxPath::run_front_end(); a failed action is an ERROR event of the TX path and counted), then a sleep until the earliest queued front-end action is due
// or at most idle_sleep_us (the slice in which a stop request and new jobs are seen); a dead stream flushes the front end (OFF now, ON dropped) every pass. Decode worker: waits
// on the decode queue's condition variable. An error of a stage is an ERROR event of its producer, never an exception and never a stop.
// Counters of the stages are plain integers written by their thread; every thread publishes a copy of its own through a SeqlockCell after each unit of work
// (rx_published() / decode_published() / tx_published()), which is what the facade's counters() reads while the threads run.
#ifndef MODEM_TRANSCEIVER_WORKER_THREADS_H
#define MODEM_TRANSCEIVER_WORKER_THREADS_H

#include <complex>
#include <cstdint>

#include "base/buffer.h"
#include "base/pointers.h"
#include "forward.h"
#include "transceiver/decode_worker.h"
#include "transceiver/rx_stage.h"
#include "transceiver/tx_path.h"

namespace modem {

enum class ThreadClass : uint8_t {
    INHERIT,   // the creator's class and priority (priority must be 0)
    OTHER,     // SCHED_OTHER (priority must be 0)
    FIFO,      // SCHED_FIFO, priority 1 .. 99
};
const char* status_name(ThreadClass cls);

struct ThreadPlacement {
    ThreadClass cls = ThreadClass::INHERIT;
    int32_t core = -1;       // -1: no pinning; else 0 .. 1023 (a core that the machine does not have is refused by the operating system at start)
    int32_t priority = 0;
};

struct WorkerPlacement {
    ThreadPlacement io, tx, decode, rx;
    bool lock_memory = false;   // mlockall at start (requirement 5); a refusal is an Error
};

// "none": every thread inherits (the placement of the PC tests).
WorkerPlacement placement_none();
// The thread layout of threading-model.md section 2 / 2c / 2d: I/O core 2 FIFO 80, TX core 2 FIFO 70, decode worker core 2 SCHED_OTHER, RX core 3 FIFO 70; memory locked.
WorkerPlacement placement_product();
// Errors: a core outside -1 .. 1023, a FIFO priority outside 1 .. 99, a priority other than 0 for INHERIT / OTHER (ARGUMENT_OUT_OF_RANGE).
ErrorOr<void> check_placement(const WorkerPlacement& placement);

enum class WorkerThread : uint8_t { IO = 0, TX = 1, DECODE = 2, RX = 3 };
static constexpr int32_t WORKER_THREAD_COUNT = 4;
const char* status_name(WorkerThread thread);

// What the threads touch; every object outlives the threads (the facade owns them and stops the threads first).
struct WorkerParts {
    NonNull<SampleIo> io;
    NonNull<RxStage> rx;
    NonNull<DecodeWorker> decode;
    NonNull<DecodeQueue> decode_queue;
    NonNull<TxPath> tx;
    NonNull<EventQueue> events;
    NonNull<Buffer<std::complex<float>>> block;   // the RX thread's block buffer (one block of device samples)
    int32_t idle_sleep_us;                        // the polling period of an idle RX / TX / I/O thread
};

// Published by the RX thread after every block.
struct RxPublished {
    RxStats stats;
    int64_t blocks;     // blocks processed
    int64_t errors;     // process_block() returned an Error (an ERROR event was posted)
};

// Published by the TX thread after every pass.
struct TxPublished {
    TxPathCounters counters;
    int64_t passes;
    int64_t errors;
    FrontEndStats front_end;        // the HAT front end's counters (all zero for RECORDING)
    int64_t front_end_error_events; // ERROR events posted because run_due() reported failed actions (one per pass that failed)
    bool driver_on;
};

// Published by the decode thread after every burst.
struct DecodePublished {
    DecodeWorkerStats stats;
    int64_t errors;
};

class WorkerThreads {
public:
    // Errors: check_placement's, out of memory.
    static ErrorOr<WorkerThreads> create(const WorkerPlacement& placement, const WorkerParts& parts);
    WorkerThreads(WorkerThreads&& other);   // set-up only: never move threads that run
    WorkerThreads(const WorkerThreads&) = delete;
    WorkerThreads& operator=(const WorkerThreads&) = delete;
    WorkerThreads& operator=(WorkerThreads&&) = delete;
    ~WorkerThreads();   // a thread that still runs is stopped (the facade stops them in its order first)

    // Creates the thread with its placement. Errors: the operating system refused it (SYSTEM_CALL_FAILED, the message carries the reason); CALL_ORDER when it runs.
    ErrorOr<void> start(WorkerThread thread);
    // Asks the thread to end and joins it (idempotent). The decode thread first finishes the bursts that are waiting.
    void stop(WorkerThread thread);
    bool running(WorkerThread thread) const;

    RxPublished rx_published() const;
    DecodePublished decode_published() const;
    TxPublished tx_published() const;
    const WorkerPlacement& placement() const;

private:
    struct Shared;
    explicit WorkerThreads(OwnPtr<Shared>&& shared);
    NonNull<Shared> sh() const;

    NullableOwnPtr<Shared> m_shared;   // null only in an object that was moved from
};

}  // namespace modem

#endif
