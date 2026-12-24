// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Scheduling jitter (task 0061 item 1c, criterion D): periodic wake-up on an absolute 1 ms grid with clock_nanosleep,
// SCHED_FIFO priority 80 if allowed (rtprio limit), memory locked, pinned to one core; histogram of the lateness.
// Throwaway spike code. Usage: jitter SECONDS [CORE] [PERIOD_US]   -> one JSON line per result, like the benchmarks.
// Also: jitter --memload SECONDS [DUTY=1]   (memcpy of 8 MB buffers in a loop: memory-bus load for the other cores;
//       DUTY < 1: busy DUTY of every 10 ms, task 0065 item 2)
#include <sched.h>
#include <sys/mman.h>
#include <time.h>
#include <cerrno>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>

static int64_t ns_of(const timespec& t) { return int64_t(t.tv_sec) * 1000000000LL + t.tv_nsec; }

static int memload(double secs) {
    const size_t N = 8u << 20;
    std::vector<char> a(N, 1), b(N, 2);
    timespec t0, t;
    clock_gettime(CLOCK_MONOTONIC, &t0);
    unsigned long n = 0;
    do {
        std::memcpy(b.data(), a.data(), N);
        std::memcpy(a.data(), b.data(), N);
        n++;
        clock_gettime(CLOCK_MONOTONIC, &t);
    } while (ns_of(t) - ns_of(t0) < int64_t(secs * 1e9));
    std::printf("{\"bench\":\"jitter\",\"variant\":\"memload\",\"param\":\"copies\",\"value\":%lu,\"unit\":\"16MB\"}\n", n);
    return 0;
}

// Duty-cycled memory load (task 0065 item 2): in every 10 ms period, memcpy in 256 kB chunks of the same 8 MB buffers for
// DUTY x 10 ms, then sleep to the end of the period (absolute clock_nanosleep).
static int memload_duty(double secs, double duty) {
    const size_t N = 8u << 20, C = 256u << 10;
    std::vector<char> a(N, 1), b(N, 2);
    const int64_t per = 10000000, busy = int64_t(duty * double(per));
    timespec t0, t; clock_gettime(CLOCK_MONOTONIC, &t0);
    int64_t next = ns_of(t0), end = ns_of(t0) + int64_t(secs * 1e9); size_t off = 0; unsigned long chunks = 0;
    while (next < end) {
        do {
            std::memcpy(b.data() + off, a.data() + off, C); off = (off + C) % N; chunks++;
            clock_gettime(CLOCK_MONOTONIC, &t);
        } while (ns_of(t) - next < busy);
        next += per;
        timespec ts{time_t(next / 1000000000LL), long(next % 1000000000LL)};
        while (clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &ts, nullptr) == EINTR) {}
    }
    std::printf("{\"bench\":\"jitter\",\"variant\":\"memload\",\"param\":\"chunks\",\"value\":%lu,\"unit\":\"256kB\",\"duty\":%.2f}\n", chunks, duty);
    return 0;
}

int main(int argc, char** argv) {
    if (argc >= 2 && std::strcmp(argv[1], "--memload") == 0) {
        double secs = argc > 2 ? std::atof(argv[2]) : 60, duty = argc > 3 ? std::atof(argv[3]) : 1.0;
        if (duty <= 0) return 0;
        return duty >= 1.0 ? memload(secs) : memload_duty(secs, duty);
    }
    double secs = argc > 1 ? std::atof(argv[1]) : 600;
    int core = argc > 2 ? std::atoi(argv[2]) : 0;
    int period_us = argc > 3 ? std::atoi(argv[3]) : 1000;
    const char* mode = std::getenv("BENCH_MODE") ? std::getenv("BENCH_MODE") : "single";

    cpu_set_t cs;
    CPU_ZERO(&cs);
    CPU_SET(core, &cs);
    sched_setaffinity(0, sizeof cs, &cs);
    bool locked = mlockall(MCL_CURRENT | MCL_FUTURE) == 0;
    sched_param sp{};
    sp.sched_priority = 80;
    bool fifo = sched_setscheduler(0, SCHED_FIFO, &sp) == 0;
    int fifo_errno = fifo ? 0 : errno;

    // histogram of lateness in 1 us bins up to 20 ms, overflow counted separately
    const int NBIN = 20000;
    std::vector<uint64_t> hist(NBIN, 0);
    uint64_t over = 0, n = 0;
    int64_t maxlate = 0;
    timespec next;
    clock_gettime(CLOCK_MONOTONIC, &next);
    const int64_t start = ns_of(next), period = int64_t(period_us) * 1000;
    int64_t tnext = start + period;
    while (tnext - start < int64_t(secs * 1e9)) {
        next.tv_sec = time_t(tnext / 1000000000LL);
        next.tv_nsec = long(tnext % 1000000000LL);
        while (clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &next, nullptr) == EINTR) {}
        timespec now;
        clock_gettime(CLOCK_MONOTONIC, &now);
        int64_t late = ns_of(now) - tnext;
        if (late > maxlate) maxlate = late;
        int64_t us = late / 1000;
        if (us < 0) us = 0;
        if (us >= NBIN) over++; else hist[size_t(us)]++;
        n++;
        tnext += period;
        // a missed period is counted as late, not skipped: the grid stays absolute
    }
    auto q = [&](double p) {
        uint64_t target = uint64_t(p * double(n)), c = 0;
        for (int i = 0; i < NBIN; i++) { c += hist[size_t(i)]; if (c > target) return i; }
        return NBIN;
    };
    uint64_t over1 = 0, over3 = 0;
    for (int i = 0; i < NBIN; i++) { if (i >= 1000) over1 += hist[size_t(i)]; if (i >= 3000) over3 += hist[size_t(i)]; }
    over1 += over; over3 += over;
    std::printf("{\"bench\":\"jitter\",\"variant\":\"%s\",\"param\":\"period_%dus\",\"mode\":\"%s\",\"wakeups\":%llu,"
                "\"median_us\":%d,\"p999_us\":%d,\"p9999_us\":%d,\"max_us\":%.1f,\"late_ge_1ms\":%llu,\"late_ge_3ms\":%llu,"
                "\"core\":%d,\"mlock\":%d,\"fifo_errno\":%d}\n",
                fifo ? "sched_fifo_80" : "sched_other", period_us, mode, (unsigned long long)n, q(0.5), q(0.999), q(0.9999),
                double(maxlate) / 1000.0, (unsigned long long)over1, (unsigned long long)over3, core, int(locked), fifo_errno);
    return 0;
}
