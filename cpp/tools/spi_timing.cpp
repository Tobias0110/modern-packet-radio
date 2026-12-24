// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// SPI timing measurement of the HAT front end (task 0097 E.2; owner's condition of 2026-12-18, design question 6; criterion: docs/cpp-port/spi-timing-criterion-0097.md).
//
// What it measures: the time a write of the SX1255 mode register (the TX driver bit, MODE 0x0F <-> 0x07) blocks the TX thread, and how late it starts and ends against its due
// time, through the library's own FrontEnd (HAT back end: perform(), next_due_mono_ns(), run_due()), once every --period-ms (default 10 ms), >= 10^5 writes (default 100000),
// alternately driver on and driver off. THE PA STAYS OFF: use_pa is false, so no GPIO line is requested or driven at all; the chip's TX bits are written (the driver bit), so
// the tool needs BOTH --allow-hardware and --allow-tx and refuses to run without them. The stream is the owner's concern: run it with the TX stream silent (this tool starts no
// transmission), the chip's TX supply off (PA control idle), the cabling as it is, the owner present.
//
// Criterion, stated BEFORE the run (the same text as the document; the defaults below are the criterion's numbers):
//   Let L = the driver lead (--driver-lead-ms, default 3.0), S = the driver settling (0.2 ms, task 0091), M = the mapping error (one I2S period: --period-frames at --rate,
//   default 128 frames at 150000 S/s = 0.853 ms), T = the turn-around budget (7.1 ms), "completion" = end of the write minus its due time (= lateness + block time).
//     C1  max(completion) + M          < (L - S) / 2        worst case inside half the lead budget
//     C2  p99.99(completion)           < (L - S) / 4        the tail well inside
//     C3  L + M + max(completion)      <= T                 the lead and the errors stay inside the turn-around
//     C4  at least 100000 writes, no failed write, no write ahead of its due time
//   A miss of any item: the tool exits 1 and prints "CRITERION MISSED": stop part E and report, the owner reopens design question 6.
//
// Product configuration (CLAUDE.md "Test board"): --placement product puts THIS thread (the TX thread's role) on core 2, SCHED_FIFO 70 and locks memory; --load-file STREAM.cf32
// starts the layer in worker mode (FILE back end, real time, looped, the product placement: I/O core 2 FIFO 80, decode worker core 2, RX core 3 FIFO 70) on a recorded
// device-rate stream (convert an I2S file with stageb_convert IN.i2sf OUT.cf32 --no-adapter), so the RX chain is loaded as in the product while the writes are timed.
// The mapping that the I/O thread would publish is exact here (the tool is its own clock): the error M is added by the criterion, not measured.
//
//   spi_timing --allow-hardware --allow-tx [--spi /dev/spidev0.0] [--writes 100000] [--period-ms 10] [--rate 150000] [--period-frames 128] [--driver-lead-ms 3.0]
//              [--speed-hz 1000000] [--placement none|product] [--load-file STREAM.cf32] [--device-rate 150000] [--out result.json]
// Output: a "Placement:" line, progress, then one "SPI_TIMING {...}" JSON line (also written to --out): per quantity (block_ns as seen outside the call with
// CLOCK_MONOTONIC_RAW, lateness_ns = start - due, completion_ns) min, p50, p99, p99.9, p99.99, max and a histogram; the load counters; the criterion with its inputs and verdict.
#include <errno.h>
#include <sched.h>
#include <sys/mman.h>
#include <time.h>

#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>

#include "base/buffer.h"
#include "base/seqlock_cell.h"
#include "rx_env.h"
#include "transceiver/burst_transceiver.h"
#include "transceiver/counter_time_map.h"
#include "transceiver/front_end.h"
#include "transceiver/monotonic_clock.h"
#include "transceiver/sample_io.h"
#include "transceiver/worker_threads.h"

using namespace modem;

namespace {

int64_t raw_ns() {
    timespec ts;
    clock_gettime(CLOCK_MONOTONIC_RAW, &ts);
    return static_cast<int64_t>(ts.tv_sec) * 1000000000 + static_cast<int64_t>(ts.tv_nsec);
}

struct Distribution {
    int64_t min, p50, p99, p999, p9999, max;
    int64_t histogram[12];   // counts per bucket; edges in HIST_EDGES_US
};
const int64_t HIST_EDGES_US[11] = {10, 20, 50, 100, 200, 500, 1000, 2000, 3000, 5000, 7100};   // bucket i: below edge i; the last: at or above the last edge

int64_t percentile(const std::vector<int64_t>& sorted, double p) {
    const size_t n = sorted.size();
    size_t rank = static_cast<size_t>(p * static_cast<double>(n));
    if (static_cast<double>(rank) < p * static_cast<double>(n))
        rank++;   // ceil
    if (rank < 1)
        rank = 1;
    return sorted[rank - 1];
}

Distribution distribution(std::vector<int64_t> values) {
    std::sort(values.begin(), values.end());
    Distribution d{};
    d.min = values.front();
    d.max = values.back();
    d.p50 = percentile(values, 0.50);
    d.p99 = percentile(values, 0.99);
    d.p999 = percentile(values, 0.999);
    d.p9999 = percentile(values, 0.9999);
    for (const int64_t v : values) {
        int32_t b = 0;
        while (b < 11 && v >= HIST_EDGES_US[b] * 1000)
            b++;
        d.histogram[b]++;
    }
    return d;
}

void print_distribution(FILE* f, const char* name, const Distribution& d) {
    fprintf(f, "\"%s\": {\"min\": %lld, \"p50\": %lld, \"p99\": %lld, \"p99.9\": %lld, \"p99.99\": %lld, \"max\": %lld, \"hist_edges_us\": [", name, static_cast<long long>(d.min),
            static_cast<long long>(d.p50), static_cast<long long>(d.p99), static_cast<long long>(d.p999), static_cast<long long>(d.p9999), static_cast<long long>(d.max));
    for (int32_t i = 0; i < 11; i++)
        fprintf(f, "%s%lld", i == 0 ? "" : ", ", static_cast<long long>(HIST_EDGES_US[i]));
    fprintf(f, "], \"hist\": [");
    for (int32_t i = 0; i < 12; i++)
        fprintf(f, "%s%lld", i == 0 ? "" : ", ", static_cast<long long>(d.histogram[i]));
    fprintf(f, "]}");
}

void print_placement(bool product, bool load) {
    cpu_set_t set;
    CPU_ZERO(&set);
    sched_getaffinity(0, sizeof set, &set);
    char cores[256] = {};
    size_t used = 0;
    for (int32_t c = 0; c < CPU_SETSIZE && used + 8 < sizeof cores; c++)
        if (CPU_ISSET(c, &set))
            used += static_cast<size_t>(snprintf(cores + used, sizeof cores - used, "%s%d", used == 0 ? "" : ",", c));
    sched_param param{};
    sched_getparam(0, &param);
    const int32_t policy = static_cast<int32_t>(sched_getscheduler(0));
    char cmdline[1024] = {};
    FILE* f = fopen("/proc/cmdline", "r");
    if (f != nullptr) {
        if (fgets(cmdline, sizeof cmdline, f) == nullptr)
            cmdline[0] = 0;
        fclose(f);
    }
    char* nl = strchr(cmdline, '\n');
    if (nl != nullptr)
        *nl = 0;
    printf("Placement: measuring thread (the TX thread's role) cores {%s}, class %s priority %d; neighbours: %s; kernel arguments (read from /proc/cmdline): %s; --placement %s\n", cores,
           policy == SCHED_FIFO ? "SCHED_FIFO" : policy == SCHED_OTHER ? "SCHED_OTHER" : "other", static_cast<int32_t>(param.sched_priority),
           load ? "the layer in worker mode on a recorded stream (I/O core 2 FIFO 80, decode core 2 OTHER, RX core 3 FIFO 70, memory locked)" : "none (no RX load)", cmdline,
           product ? "product" : "none (NOT the product configuration)");
}

}  // namespace

int main(int argc, char** argv) {
    const char* spi_path = "/dev/spidev0.0";
    const char* load_file = nullptr;
    const char* out_path = nullptr;
    bool allow_hardware = false, allow_tx = false, product = false;
    int64_t writes = 100000, rate = 150000, period_frames = 128, speed_hz = 1000000, device_rate = 150000;
    double period_ms = 10.0, lead_ms = 3.0;
    for (int32_t i = 1; i < argc; i++) {   // argc / argv: the C interface of main
        const bool more = i + 1 < argc;
        if (strcmp(argv[i], "--allow-hardware") == 0)
            allow_hardware = true;
        else if (strcmp(argv[i], "--allow-tx") == 0)
            allow_tx = true;
        else if (strcmp(argv[i], "--spi") == 0 && more)
            spi_path = argv[++i];
        else if (strcmp(argv[i], "--writes") == 0 && more)
            writes = strtoll(argv[++i], nullptr, 10);
        else if (strcmp(argv[i], "--period-ms") == 0 && more)
            period_ms = strtod(argv[++i], nullptr);
        else if (strcmp(argv[i], "--rate") == 0 && more)
            rate = strtoll(argv[++i], nullptr, 10);
        else if (strcmp(argv[i], "--period-frames") == 0 && more)
            period_frames = strtoll(argv[++i], nullptr, 10);
        else if (strcmp(argv[i], "--driver-lead-ms") == 0 && more)
            lead_ms = strtod(argv[++i], nullptr);
        else if (strcmp(argv[i], "--speed-hz") == 0 && more)
            speed_hz = strtoll(argv[++i], nullptr, 10);
        else if (strcmp(argv[i], "--load-file") == 0 && more)
            load_file = argv[++i];
        else if (strcmp(argv[i], "--device-rate") == 0 && more)
            device_rate = strtoll(argv[++i], nullptr, 10);
        else if (strcmp(argv[i], "--out") == 0 && more)
            out_path = argv[++i];
        else if (strcmp(argv[i], "--placement") == 0 && more) {
            const char* p = argv[++i];
            if (strcmp(p, "product") == 0)
                product = true;
            else if (strcmp(p, "none") != 0) {
                fprintf(stderr, "spi_timing: --placement none|product\n");
                return 2;
            }
        } else {
            fprintf(stderr, "usage: spi_timing --allow-hardware --allow-tx [--spi PATH] [--writes N] [--period-ms 10] [--rate 150000] [--period-frames 128] [--driver-lead-ms 3.0] "
                            "[--speed-hz 1000000] [--placement none|product] [--load-file STREAM.cf32] [--device-rate 150000] [--out FILE]\n");
            return 2;
        }
    }
    if (!allow_hardware || !allow_tx) {
        fprintf(stderr, "spi_timing: refusing to run: it writes the SX1255's mode register (TX driver bit) over SPI; both --allow-hardware and --allow-tx are required "
                        "(the owner's go for the run, the TX stream silent, the PA control idle)\n");
        return 2;
    }
    if (writes < 2 || period_ms <= 0.0 || rate < 1 || period_frames < 1 || lead_ms <= 0.2 || speed_hz < 1 || device_rate < 1) {
        fprintf(stderr, "spi_timing: bad numbers (writes >= 2, period-ms > 0, rate >= 1, period-frames >= 1, driver-lead-ms > 0.2)\n");
        return 2;
    }

    // the RX load: the layer in worker mode on the recorded stream
    NullableOwnPtr<BurstTransceiver> layer;
    auto events_created = Buffer<Event>::create(512);
    if (events_created.is_error()) {
        fprintf(stderr, "spi_timing: out of memory\n");
        return 2;
    }
    Buffer<Event> events_buffer = events_created.release_value();
    if (load_file != nullptr) {
        TransceiverConfig config;
        config.mode = TransceiverMode::WORKER;
        config.io_backend = IoBackend::FILE;
        config.io_realtime = true;
        config.io_loop = true;
        config.rx.device_rate = static_cast<int32_t>(device_rate);
        modem_tool::rx_config_from_environment(config.rx);
        config.placement = product ? placement_product() : placement_none();
        if (!set_io_path(config.io_rx_path, load_file)) {
            fprintf(stderr, "spi_timing: the load file path is longer than %d characters\n", IO_PATH_MAX - 1);
            return 2;
        }
        auto created = BurstTransceiver::create(config);
        if (created.is_error()) {
            fprintf(stderr, "spi_timing: create the layer: %s\n", created.error().message().chars());
            return 2;
        }
        auto owner = OwnPtr<BurstTransceiver>::create_from(created.release_value());
        if (owner.is_error()) {
            fprintf(stderr, "spi_timing: out of memory\n");
            return 2;
        }
        layer.set(owner.release_value());
        auto started = layer.get()->start();
        if (started.is_error()) {
            fprintf(stderr, "spi_timing: start the layer: %s\n", started.error().message().chars());
            return 2;
        }
    }

    // this thread is the TX thread's role: core 2, SCHED_FIFO 70, memory locked (threading-model.md section 2)
    if (product) {
        cpu_set_t set;
        CPU_ZERO(&set);
        CPU_SET(2, &set);
        if (sched_setaffinity(0, sizeof set, &set) != 0) {
            fprintf(stderr, "spi_timing: cannot pin to core 2: %s\n", strerror(errno));
            return 2;
        }
        sched_param param{};
        param.sched_priority = 70;
        if (sched_setscheduler(0, SCHED_FIFO, &param) != 0) {
            fprintf(stderr, "spi_timing: cannot set SCHED_FIFO 70: %s\n", strerror(errno));
            return 2;
        }
        if (mlockall(MCL_CURRENT | MCL_FUTURE) != 0) {
            fprintf(stderr, "spi_timing: cannot lock memory: %s\n", strerror(errno));
            return 2;
        }
    }
    print_placement(product, load_file != nullptr);

    HatFrontEndConfig fc;
    if (!set_io_path(fc.spi_path, spi_path)) {
        fprintf(stderr, "spi_timing: the SPI path is longer than %d characters\n", IO_PATH_MAX - 1);
        return 2;
    }
    fc.spi_speed_hz = static_cast<uint32_t>(speed_hz);
    fc.device_rate = static_cast<int32_t>(rate);
    fc.allow_tx = true;
    fc.use_pa = false;   // the PA stays off: no GPIO line is touched
    const int64_t t0 = monotonic_ns();
    SeqlockCell<CounterTimeMap> map{CounterTimeMap{0, t0}};   // device sample 0 is at t0; the tool is its own I/O thread
    auto created = FrontEnd::create_hat(fc, front_end_os_real(), NonNull<const SeqlockCell<CounterTimeMap>>::from_pointer(&map), 4);
    if (created.is_error()) {
        fprintf(stderr, "spi_timing: front end: %s\n", created.error().message().chars());
        return 2;
    }
    FrontEnd fe = created.release_value();

    std::vector<int64_t> block, lateness, completion;
    block.reserve(static_cast<size_t>(writes));
    lateness.reserve(static_cast<size_t>(writes));
    completion.reserve(static_cast<size_t>(writes));
    const int64_t period_ns = static_cast<int64_t>(period_ms * 1e6);
    const int64_t first = t0 + 200000000;   // 200 ms to settle
    int64_t early = 0, failed = 0;
    printf("spi_timing: %lld writes (driver on / off alternately) every %.3f ms on %s, SPI %lld Hz, device rate %lld S/s%s\n", static_cast<long long>(writes), period_ms, spi_path,
           static_cast<long long>(speed_hz), static_cast<long long>(rate), load_file != nullptr ? ", RX chain loaded" : ", NO RX load");
    fflush(stdout);
    const int64_t wall_start = monotonic_ns();
    for (int64_t i = 0; i < writes; i++) {
        const int64_t intended = first + i * period_ns;
        const int64_t sample = (intended - t0) * rate / 1000000000;   // floor: the due time is at or before the intended time
        fe.perform(i % 2 == 0 ? FrontEndAction::TX_DRIVER_ON : FrontEndAction::TX_DRIVER_OFF, DeviceSample(sample));
        sleep_until_ns(fe.next_due_mono_ns());
        const int64_t r0 = raw_ns();
        const FrontEndRunResult r = fe.run_due();
        const int64_t r1 = raw_ns();
        if (r.executed != 1 || r.failed != 0) {
            failed++;
            continue;   // a failed write is counted; its numbers would not be a write time
        }
        const FrontEndTiming t = fe.timing(fe.timing_count() - 1);
        const int64_t late = t.start_ns - t.due_ns;
        if (late < 0)
            early++;
        block.push_back(r1 - r0);
        lateness.push_back(late);
        completion.push_back(t.end_ns - t.due_ns);
        if (load_file != nullptr && i % 64 == 0) {   // the consumer of the events: poll, release the result slots (a real reader copies the bytes first)
            while (true) {
                const int32_t n = layer.get()->poll_events(events_buffer.span());
                for (int32_t k = 0; k < n; k++)
                    if (events_buffer[k].kind == EventKind::BURST_RECEIVED)
                        layer.get()->release_result(events_buffer[k]);
                if (n < events_buffer.size())
                    break;
            }
        }
        if (i % 10000 == 9999) {
            printf("  %lld writes done, %.0f s\n", static_cast<long long>(i + 1), static_cast<double>(monotonic_ns() - wall_start) / 1e9);
            fflush(stdout);
        }
    }
    const double wall_s = static_cast<double>(monotonic_ns() - wall_start) / 1e9;
    fe.flush();   // nothing is queued; the front end's destructor puts the driver bit off (MODE 0x07)

    TransceiverCounters counters{};
    bool load_ok = true;
    if (load_file != nullptr) {
        counters = layer.get()->counters();
        auto stopped = layer.get()->stop();
        load_ok = !stopped.is_error() && counters.rx_errors == 0 && counters.rx_overflows == 0;
    }
    if (block.empty()) {
        fprintf(stderr, "spi_timing: no successful write (failed %lld)\n", static_cast<long long>(failed));
        return 1;
    }
    const Distribution db = distribution(block), dl = distribution(lateness), dc = distribution(completion);
    const double L = lead_ms * 1e6, S = 0.2e6, M = static_cast<double>(period_frames) * 1e9 / static_cast<double>(rate), T = 7.1e6;
    const double worst = static_cast<double>(dc.max), p9999 = static_cast<double>(dc.p9999);
    const bool c1 = worst + M < (L - S) / 2.0;
    const bool c2 = p9999 < (L - S) / 4.0;
    const bool c3 = L + M + worst <= T;
    const bool c4 = static_cast<int64_t>(block.size()) >= 100000 && failed == 0 && early == 0;
    const bool pass = c1 && c2 && c3 && c4 && load_ok;

    FILE* outputs[2] = {stdout, nullptr};
    if (out_path != nullptr)
        outputs[1] = fopen(out_path, "w");
    for (FILE* f : outputs) {
        if (f == nullptr)
            continue;
        fprintf(f, "SPI_TIMING {\"writes\": %lld, \"failed\": %lld, \"early\": %lld, \"period_ms\": %.3f, \"wall_s\": %.1f, \"spi_speed_hz\": %lld, \"placement\": \"%s\", \"rx_load\": %s, ",
                static_cast<long long>(block.size()), static_cast<long long>(failed), static_cast<long long>(early), period_ms, wall_s, static_cast<long long>(speed_hz),
                product ? "product" : "none", load_file != nullptr ? "true" : "false");
        print_distribution(f, "block_ns", db);
        fprintf(f, ", ");
        print_distribution(f, "lateness_ns", dl);
        fprintf(f, ", ");
        print_distribution(f, "completion_ns", dc);
        fprintf(f, ", \"load\": {\"blocks\": %lld, \"rx_errors\": %lld, \"rx_overflows\": %lld, \"io_periods\": %lld, \"events_critical_lost_sum\": %llu}, ",
                static_cast<long long>(counters.blocks), static_cast<long long>(counters.rx_errors), static_cast<long long>(counters.rx_overflows), static_cast<long long>(counters.io_periods),
                static_cast<unsigned long long>(counters.events_critical_lost[0] + counters.events_critical_lost[1] + counters.events_critical_lost[2] + counters.events_critical_lost[3] +
                                                counters.events_critical_lost[4]));
        fprintf(f, "\"criterion\": {\"driver_lead_ns\": %.0f, \"settling_ns\": %.0f, \"mapping_error_ns\": %.0f, \"turnaround_ns\": %.0f, \"max_completion_ns\": %.0f, "
                   "\"p99.99_completion_ns\": %.0f, \"C1_worst_plus_mapping_below_half_budget\": %s, \"C2_p9999_below_quarter_budget\": %s, \"C3_inside_turnaround\": %s, "
                   "\"C4_count_no_failures\": %s, \"load_ok\": %s, \"pass\": %s}}\n",
                L, S, M, T, worst, p9999, c1 ? "true" : "false", c2 ? "true" : "false", c3 ? "true" : "false", c4 ? "true" : "false", load_ok ? "true" : "false", pass ? "true" : "false");
        if (f != stdout)
            fclose(f);
    }
    if (!pass)
        printf("CRITERION MISSED: stop part E and report; the owner reopens design question 6 (see docs/cpp-port/spi-timing-criterion-0097.md)\n");
    return pass ? 0 : 1;
}
