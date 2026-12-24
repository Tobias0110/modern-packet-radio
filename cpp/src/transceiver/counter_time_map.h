// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The mapping from the device-sample counter to CLOCK_MONOTONIC (task 0097 E.1; burst-transceiver-design.md part 7, question 6): the I/O thread publishes, once per
// I2S period, a pair (counter, time): the device counter after the period and the monotonic time at which the thread saw the period complete. The TX thread reads
// it through a SeqlockCell (one writer, no lock, no wait) and converts the due sample of a front-end action to a time by extrapolating at the nominal device rate:
//     time(due) = mono_ns + (due - counter) x 1e9 / device_rate        (integer arithmetic, rounded toward minus infinity)
// STAMP CONVENTION (task 0097 E.1, SampleIo): the pair is (the device counter AFTER the period = the position of the next RX sample, the time at which that period was
// complete). ALSA: the monotonic time at which the capture read of the period returned (AlsaStream::last_read_end_ns(), taken before the TX period is written, so the playback
// write does not delay the stamp); after a stream recovery: the time after the restart. FILE in real time: the scheduled end of the period (when a device at the device
// rate would have delivered it; the timer jitter is the error). FILE as fast as possible: the time of the push (no real-time meaning; timing tests use real time).
// The I/O thread publishes the pair once per period (CounterTimeMapCell); the TX thread reads it without a lock and without a wait.
// ERROR of the conversion, stated: at most ONE I2S PERIOD (the read returns when the period has been captured, so the true time of the period's last sample is up to the
// wake-up latency before the stamp; a due sample that lies ahead is then extrapolated at the nominal rate; 64-128 frames = 0.43-0.85 ms at 150 kS/s) plus the clock offset
// times the extrapolation distance (50 ppm x (due - counter) / rate, 50 us at one second
// ahead). The TX thread places an action at most a few hundred ms ahead, so the period dominates. A cell that was never published (generation 0, mono_ns 0) is
// not valid: the conversion says so and the front end acts at once (counted). The product of (due - counter) and 1e9 must fit int64_t: |due - counter| below 9e9
// samples (17 hours at 150 kS/s), which the caller keeps by taking the map after every period.
#ifndef MODEM_TRANSCEIVER_COUNTER_TIME_MAP_H
#define MODEM_TRANSCEIVER_COUNTER_TIME_MAP_H

#include <cstdint>

#include "base/closed_types.h"
#include "base/seqlock_cell.h"
#include "forward.h"

namespace modem {

struct CounterTimeMap {
    int64_t counter = 0;   // the device counter at the stamp (the position of the next RX sample)
    int64_t mono_ns = 0;   // CLOCK_MONOTONIC at the stamp; 0 = never published
    bool valid() const { return mono_ns != 0; }
};

// The cell with its one writer (the I/O thread) and its readers. A SeqlockCell cannot move, so the holder is moved (set-up only) by publishing its value into a new cell
// (the pattern of the Settings holder of the facade).
struct CounterTimeMapCell {
    SeqlockCell<CounterTimeMap> cell;
    CounterTimeMapCell() : cell(CounterTimeMap{}) {}
    CounterTimeMapCell(CounterTimeMapCell&& other) : cell(other.cell.read().value) {}
};

// The CLOCK_MONOTONIC time of device sample `due` at `device_rate` samples per second (device_rate > 0).
inline int64_t counter_to_mono_ns(const CounterTimeMap& map, int32_t device_rate, DeviceSample due) {
    const int64_t distance = due.index() - map.counter;
    const int64_t scaled = distance * 1000000000;
    const int64_t rate = device_rate;
    int64_t whole = scaled / rate;
    if (scaled % rate < 0)
        whole -= 1;   // floor, as stated
    return map.mono_ns + whole;
}

}  // namespace modem

#endif
