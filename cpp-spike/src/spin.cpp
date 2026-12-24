// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Busy loop with memory traffic, used by run_board.sh to load the other cores (memory and thermal effect).
// Usage: spin SECONDS [DUTY=1.0]   DUTY < 1: busy DUTY of every 10 ms period, sleep the rest (clock_nanosleep absolute; task 0065 item 2)
#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <ctime>
static float buf[1 << 18];  // 1 MB, larger than the L1 / half of the L2
static double now_s() { timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return double(t.tv_sec) + 1e-9 * double(t.tv_nsec); }
int main(int argc, char** argv) {
    double secs = argc > 1 ? std::atof(argv[1]) : 10;
    double duty = argc > 2 ? std::atof(argv[2]) : 1.0;
    double t0 = now_s(), next = t0;
    float acc = 0;
    if (duty >= 0.9999) {
        for (;;) {
            for (int i = 0; i < (1 << 18); i++) { buf[i] = buf[i] * 0.999f + 1.0f; acc += buf[i]; }
            if (now_s() - t0 > secs) break;
        }
    } else {
        const double PER = 0.010;
        while (now_s() - t0 < secs) {
            double busy_end = next + duty * PER;
            while (now_s() < busy_end) for (int i = 0; i < 2048; i++) { buf[i] = buf[i] * 0.999f + 1.0f; acc += buf[i]; }
            next += PER;
            double now = now_s();
            if (next > now) {
                timespec ts; ts.tv_sec = time_t(next); ts.tv_nsec = long((next - double(ts.tv_sec)) * 1e9);
                while (clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &ts, nullptr) == EINTR) {}
            } else next = now;
        }
    }
    std::printf("%g\n", acc);
    return 0;
}
