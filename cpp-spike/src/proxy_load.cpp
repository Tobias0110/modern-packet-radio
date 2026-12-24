// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Long-running proxy load for task 0064 item 3(b) (jitter matrix step 4, I2S D2 with the real arrangement). Throwaway spike code.
// Same kernels as bench_concurrent.cpp, but one long-running process per role that never restarts (tests the claim that the
// 1.6 ms outliers of step 3b came from exec / exit of the restarted bench_tx), with a fixed CPU duty per wall second:
//   proxy_load rx SECONDS CORE FIFO [TARGET=0.43]  each second: gated idle second + burst decodes (NEON Viterbi) until TARGET
//                                                   s of CPU are used, then sleep to the next second (A1 conforming NEON 0.426)
//   proxy_load tx SECONDS CORE FIFO [EVERY_S=1.0]  every EVERY_S: burst build 7936 B + ACK build + 226.4 -> 192 adapter on both
//   proxy_load rx SECONDS CORE FIFO TARGET FLOOD_AT_S FLOOD_S   task 0065 item 1(c): flood model. Input arrives at 1 s per s; work due
//                                                   per input second = TARGET s of CPU, FLOOD_COST (8th arg, default 1.3) CPU s during
//                                                   [FLOOD_AT_S, +FLOOD_S) where burst_decode runs back to back (100 % of the core, 130 % due).
//                                                   Work done = thread CPU time; the backlog (reported in seconds of input = cpu / TARGET) is
//                                                   drained work-conserving at up to 100 % CPU after the flood; backlog beyond CAP_S (9th arg,
//                                                   default 1 s; task 0066 item 5) is dropped; steps of 10 ms since task 0066
//                                                   (bench_overload idea). One JSON line per second during the flood and 5 s after it, then
//                                                   a line with the recovery time (until the backlog is 0 again).
// FIFO 0 = SCHED_OTHER. Prints one JSON line every 10 s and a final line (CPU per wall second, iterations).
#include <pthread.h>
#include <sched.h>
#include <time.h>
#include <unistd.h>
#include <algorithm>
#include <cstring>
#include <string>
#include "bench.h"
#include "tx_proxy.h"
#include "pipeline_proxy.h"

static double cpu_s() { timespec ts; clock_gettime(CLOCK_THREAD_CPUTIME_ID, &ts); return double(ts.tv_sec) + 1e-9 * double(ts.tv_nsec); }
static double mono_s() { timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts); return double(ts.tv_sec) + 1e-9 * double(ts.tv_nsec); }
static void sleep_until(double t) {
    timespec ts; ts.tv_sec = time_t(t); ts.tv_nsec = long((t - double(ts.tv_sec)) * 1e9);
    while (clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &ts, nullptr) == EINTR) {}
}

int main(int argc, char** argv) {
    if (argc < 5) { std::fprintf(stderr, "usage: proxy_load rx|tx SECONDS CORE FIFO [TARGET|EVERY_S]\n"); return 2; }
    std::string role = argv[1];
    double secs = std::atof(argv[2]); int core = std::atoi(argv[3]), fifo = std::atoi(argv[4]);
    double par = argc > 5 ? std::atof(argv[5]) : (role == "rx" ? 0.43 : 1.0);
    if (role != "rx" && role != "tx") { std::fprintf(stderr, "role must be rx or tx\n"); return 2; }
    cpu_set_t cs; CPU_ZERO(&cs); CPU_SET(core, &cs);
    if (sched_setaffinity(0, sizeof cs, &cs) != 0) std::perror("sched_setaffinity");
    if (fifo > 0) { sched_param sp{}; sp.sched_priority = fifo; if (sched_setscheduler(0, SCHED_FIFO, &sp) != 0) std::perror("sched_setscheduler"); }
    bench::Rng r;
    tx::init(); ra::init_taps();
    static kern::ViterbiTables T;
    bool neon = false;
#ifdef HAVE_VITERBI_NEON
    neon = true;
#endif
    if (role == "rx") { proxy_init_base(r); proxy_init_gate(r); proxy_init_pffft(); proxy_init_gated(); }
    if (role == "rx" && argc > 7) {
        double flood_at = std::atof(argv[6]), flood_s = std::atof(argv[7]);
        double fcost = argc > 8 ? std::atof(argv[8]) : 1.3;  // CPU seconds due per input second during the flood (1.3 = bench_overload: 130 % of a core)
        double cap_s = argc > 9 ? std::atof(argv[9]) : 1.0;  // task 0066 item 5: backlog cap in seconds of input (was fixed at 1 s)
        double tgt = par > 0.01 ? par : 0.01;
        // Work is counted in CPU seconds, in steps of DT = 10 ms (task 0066: the 1 s steps of task 0065 rounded every recovery
        // up to 1 s). Due per step: TARGET x DT (normal) or FLOOD_COST x DT (flood); done = thread CPU time. Normal seconds start
        // with the idle work set (idle_whole), then small FIR blocks (about 1 ms each) until the due work is done; during the
        // flood the thread works the whole step. The backlog is reported in seconds of input (backlog_cpu / TARGET); backlog
        // beyond CAP_S seconds of input is dropped (counted in dropped_s).
        const double DT = 0.01;
        auto unit = [&]() { fir_best(xin, ybuf, 2048, h81, 81); };
        double t0f = mono_s(), due = 0, done_tot = 0, dropped_tot = 0, flood_end = flood_at + flood_s, recovery = -1, normal = -1, backlog_max = 0;
        double sec_cpu = 0, sec_bmax = 0, sec_drop = 0;
        const long steps = long(secs / DT);
        for (long k = 0; k < steps; k++) {
            double ts = t0f + double(k) * DT, te = ts + DT, tk = double(k) * DT;
            sleep_until(ts);
            bool flood = tk >= flood_at - 1e-9 && tk < flood_end - 1e-9;
            due += (flood ? fcost : tgt) * DT;
            double cs0 = cpu_s();
            if (!flood && k % 100 == 0) idle_whole(GATE_B);
            if (flood) { while (mono_s() < te) unit(); }
            else while (due - (done_tot + (cpu_s() - cs0)) > 0 && mono_s() < te) unit();
            double d = cpu_s() - cs0;
            done_tot += d; sec_cpu += d;
            double backlog = std::max(0.0, due - done_tot);  // cpu seconds
            // work done ahead (the idle work set at the start of a second, the last FIR block of a step) is credited
            double capc = cap_s * tgt;
            if (backlog > capc) { double dr = (backlog - capc) / tgt; dropped_tot += dr; sec_drop += dr; due = done_tot + capc; backlog = capc; }
            backlog_max = std::max(backlog_max, backlog / tgt); sec_bmax = std::max(sec_bmax, backlog / tgt);
            bool after = tk >= flood_end - 1e-9;
            if (after && recovery < 0 && backlog <= 1e-9) recovery = tk + DT - flood_end;
            if (k % 100 == 99) {
                int sec = int(k / 100);
                bool fl_sec = sec >= flood_at && double(sec) < flood_end;
                if (double(sec) >= flood_end && normal < 0 && sec_cpu <= 1.1 * tgt) normal = double(sec + 1) - flood_end;
                if (fl_sec || (double(sec) >= flood_end && double(sec) < flood_end + 5))
                    std::printf("{\"bench\":\"proxy_load\",\"variant\":\"flood\",\"t_s\":%d,\"flood\":%d,\"cpu\":%.4f,\"backlog_max_s\":%.4f,\"backlog_s\":%.4f,\"dropped_s\":%.4f}\n",
                                sec, fl_sec ? 1 : 0, sec_cpu, sec_bmax, backlog / tgt, sec_drop);
                std::fflush(stdout);
                sec_cpu = 0; sec_bmax = 0; sec_drop = 0;
            }
        }
        std::printf("{\"bench\":\"proxy_load\",\"variant\":\"flood_final\",\"target\":%.3f,\"flood_at_s\":%.1f,\"flood_s\":%.1f,\"flood_cost\":%.2f,\"cap_s\":%.2f,\"step_s\":%.2f,"
                    "\"recovery_s\":%.2f,\"normal_s\":%.0f,\"backlog_max_s\":%.4f,\"dropped_s\":%.4f,\"core\":%d,\"fifo\":%d,"
                    "\"note\":\"recovery_s = time after the flood until the backlog is 0 (step 10 ms; -1: not within the run); normal_s = end of the first whole second after the flood with cpu <= 1.1 x target\"}\n",
                    tgt, flood_at, flood_s, fcost, cap_s, DT, recovery, normal, backlog_max, dropped_tot, core, fifo);
        return 0;
    }
    double t0 = mono_s(), c0 = cpu_s(), next = t0, rep_t = t0 + 10, rep_c = c0; uint64_t iters = 0, bursts = 0;
    while (mono_s() - t0 < secs) {
        double cs0 = cpu_s();
        if (role == "rx") {
            idle_whole(GATE_B);
            while (cpu_s() - cs0 < par) { burst_decode(T, neon); bursts++; }
            next += 1.0;
        } else {
#if defined(__ARM_NEON)
            tx::build_burst<true>(); tx::build_ack<true>();
#else
            tx::build_burst<false>(); tx::build_ack<false>();
#endif
            std::memset(ra::xin, 0, sizeof(kern::cf) * 15);
            std::memcpy(ra::xin + 15, tx::out_burst, sizeof(kern::cf) * tx::BURST_LEN);
            std::memset(ra::xin + 15 + tx::BURST_LEN, 0, sizeof(kern::cf) * 200);
            ra::run_n(ra::xin, ra::yout, 419);
            std::memcpy(ra::xin + 15, tx::out_ack, sizeof(kern::cf) * tx::ACK_LEN);
            std::memset(ra::xin + 15 + tx::ACK_LEN, 0, sizeof(kern::cf) * 200);
            ra::run_n(ra::xin, ra::yout, 32);
            bench::sink(ra::yout);
            next += par;
        }
        iters++;
        double now = mono_s();
        if (now >= rep_t) {
            double c = cpu_s();
            std::printf("{\"bench\":\"proxy_load\",\"variant\":\"%s\",\"t_s\":%.0f,\"cpu_per_s\":%.4f,\"iters\":%llu,\"bursts\":%llu}\n",
                        role.c_str(), now - t0, (c - rep_c) / (now - rep_t + 10), (unsigned long long)iters, (unsigned long long)bursts);
            std::fflush(stdout); rep_t += 10; rep_c = c;
        }
        if (next > now) sleep_until(next); else next = now;  // behind: no catch-up burst
    }
    double tw = mono_s() - t0, tc = cpu_s() - c0;
    std::printf("{\"bench\":\"proxy_load\",\"variant\":\"%s_final\",\"wall_s\":%.1f,\"cpu_per_s\":%.4f,\"iters\":%llu,\"bursts\":%llu,\"core\":%d,\"fifo\":%d,\"neon_viterbi\":%d}\n",
                role.c_str(), tw, tc / tw, (unsigned long long)iters, (unsigned long long)bursts, core, fifo, neon);
    return 0;
}
