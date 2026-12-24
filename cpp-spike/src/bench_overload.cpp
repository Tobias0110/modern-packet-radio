// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Criterion A2 proxy (task 0062 item 2b): the overload policy of docs/cpp-port/threading-model.md section 5.
// Throwaway spike code. Two threads:
//   I/O thread: one 10 ms block descriptor per 10 ms on an absolute grid (SCHED_FIFO 80 if allowed), never blocks.
//   RX thread:  takes blocks; if the backlog exceeds BOUND (200 ms) it drops the oldest whole blocks, counts them and treats the
//               next block as a discontinuity (every burst in progress ends without an event); then it does the block's work.
// Work per block is a CPU-cost proxy, not the receiver: K=7 Viterbi steps (NEON on ARM) calibrated to the measured costs
// (task 0061 / 0062 A1): idle search + resampler 1.97 ms per 10 ms block; normal traffic = exchanges of a 250 B 64-QAM 5/6
// burst (6 blocks) and 5 blocks of turn-around + ACK, burst work 25.6 ms per exchange (data burst + ACK decode) -> A1 0.43;
// flood = back-to-back worst-cost burst blocks offered at FLOOD x real time (13 ms of work per 10 ms block at 1.3).
// Phases: 5 s normal, 10 s flood, 15 s normal. Output: JSON lines (bench "overload").
// Usage: bench_overload [FLOOD_FACTOR=1.3] [RX_CORE=0] [IO_CORE=1]      bench_overload --harden   (special inputs)
#include "bench.h"
#include "kernels.h"
#include <atomic>
#include <cmath>
#include <limits>
#include <pthread.h>
#include <sched.h>
#include <sys/mman.h>
#include <thread>
#include <vector>

namespace {
constexpr int BLOCK_US = 10000, BOUND = 20, CAP = 256;
constexpr int NORMAL1 = 500, FLOOD = 1000, NORMAL2 = 1500;  // blocks per phase
enum Kind : uint8_t { NOISE, BURST };
struct Desc { int64_t t_ns; int32_t seq; Kind kind; int32_t burst_id_lo; int8_t pos, last; };
Desc ring[CAP];
std::atomic<int64_t> head{0};
std::atomic<bool> io_done{false};

int64_t now_ns() { timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return int64_t(t.tv_sec) * 1000000000LL + t.tv_nsec; }
void pin(int core) { cpu_set_t cs; CPU_ZERO(&cs); CPU_SET(core, &cs); sched_setaffinity(0, sizeof cs, &cs); }

// ---- work proxy: Viterbi steps
kern::ViterbiTables T;
#ifdef HAVE_VITERBI_NEON
kern::ViterbiNeonTables* NT;
#endif
constexpr int VN = 4000;
int8_t vllr[2 * VN];
uint64_t vdec[VN];
uint8_t vbits[VN];
double steps_per_ms = 0;
void vit(int n) {
#ifdef HAVE_VITERBI_NEON
    kern::viterbi_i16_neon(T, *NT, vllr, n, vdec, vbits);
#else
    kern::viterbi_i16(T, vllr, n, vdec, vbits);
#endif
    bench::sink(vbits);
}
void work_ms(double ms) {
    long steps = long(ms * steps_per_ms);
    while (steps > 0) { int n = int(steps > VN ? VN : steps); vit(n < 8 ? 8 : n); steps -= n; }
}

// traffic: what kind is block seq, and the burst it belongs to
Desc describe(int seq, double flood) {
    Desc d{}; d.seq = seq; d.kind = NOISE;
    (void)flood;
    if (seq >= NORMAL1 && seq < NORMAL1 + FLOOD) {  // flood: back-to-back bursts of 6 blocks
        int k = seq - NORMAL1;
        d.kind = BURST; d.burst_id_lo = 100000 + k / 6; d.pos = int8_t(k % 6); d.last = (k % 6) == 5;
    } else {  // normal: 11-block exchange, blocks 0-5 the data burst
        int k = seq % 11;
        if (k < 6) { d.kind = BURST; d.burst_id_lo = seq / 11; d.pos = int8_t(k); d.last = k == 5; }
    }
    return d;
}

void io_thread(int core, double flood) {
    pin(core);
    sched_param sp{}; sp.sched_priority = 80; sched_setscheduler(0, SCHED_FIFO, &sp);
    int64_t t = now_ns();
    for (int seq = 0; seq < NORMAL1 + FLOOD + NORMAL2; seq++) {
        t += int64_t(BLOCK_US) * 1000;
        timespec ts{time_t(t / 1000000000LL), long(t % 1000000000LL)};
        while (clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &ts, nullptr) == EINTR) {}
        Desc d = describe(seq, flood); d.t_ns = t;
        int64_t h = head.load(std::memory_order_relaxed);
        ring[h % CAP] = d;
        head.store(h + 1, std::memory_order_release);
    }
    io_done = true;
}

int run(double flood, int rx_core, int io_core) {
    pin(rx_core);
    // calibrate the work proxy on this core
    { auto s = bench::measure([] { vit(VN); }, 30, 3); steps_per_ms = VN / (s.median * 1e3); }
    bench::emit_value("overload", "calib", "viterbi_steps_per_ms", steps_per_ms, "steps/ms");
    const double IDLE_MS = 1.97, NORMAL_BURST_MS = 25.6 / 6, FLOOD_MS = flood * 10.0;
    std::thread io(io_thread, io_core, flood);
    int64_t tail = 0, dropped = 0, discont = 0, backlog_max = 0;
    long normal2_bursts_done = 0, normal2_bursts_lost = 0, flood_done = 0, flood_lost = 0, normal1_lost = 0;
    int cur_burst = -1, cur_pos = -1;
    bool broken = false;
    double recovery_ms = -1, work_busy_ms = 0;
    int64_t flood_end_ns = 0;
    const int first_post = NORMAL1 + FLOOD;
    while (true) {
        int64_t h = head.load(std::memory_order_acquire);
        if (h == tail) { if (io_done && head.load() == tail) break; std::this_thread::yield(); continue; }
        int64_t backlog = h - tail;
        if (backlog > backlog_max) backlog_max = backlog;
        if (backlog > BOUND) {  // policy: drop the oldest whole blocks, discontinuity with the next one
            dropped += backlog - BOUND; tail = h - BOUND; discont++;
            if (cur_burst >= 0) broken = true;
        }
        Desc d = ring[tail % CAP];
        tail++;
        if (d.seq >= first_post && flood_end_ns == 0) flood_end_ns = d.t_ns;
        if (flood_end_ns && recovery_ms < 0 && h - tail <= 1 && d.seq >= first_post)
            recovery_ms = (now_ns() - flood_end_ns) / 1e6;
        // burst bookkeeping: a burst is decoded if all its blocks were processed in order without a discontinuity
        if (d.kind == BURST) {
            if (d.pos == 0 || d.burst_id_lo != cur_burst) { cur_burst = d.burst_id_lo; cur_pos = -1; broken = d.pos != 0; }
            if (d.pos != cur_pos + 1) broken = true;
            cur_pos = d.pos;
        }
        double t0 = now_ns();
        bool in_flood = d.seq >= NORMAL1 && d.seq < first_post;
        work_ms(IDLE_MS + (d.kind == BURST ? (in_flood ? FLOOD_MS - IDLE_MS : NORMAL_BURST_MS) : 0));
        work_busy_ms += (now_ns() - t0) / 1e6;
        if (d.kind == BURST && d.last) {
            bool ok = !broken;
            if (in_flood) (ok ? flood_done : flood_lost)++;
            else if (d.seq >= first_post) (ok ? normal2_bursts_done : normal2_bursts_lost)++;
            else if (!ok) normal1_lost++;
            cur_burst = -1; broken = false;
        }
    }
    io.join();
    long normal2_expected = 0;
    for (int s = first_post; s < NORMAL1 + FLOOD + NORMAL2; s++) { Desc d = describe(s, flood); normal2_expected += d.kind == BURST && d.last; }
    char v[32]; std::snprintf(v, sizeof v, "flood_%.2f", flood);
    bench::emit_value("overload", v, "backlog_max_ms", double(backlog_max) * BLOCK_US / 1000, "ms");
    bench::emit_value("overload", v, "dropped_blocks", double(dropped), "blocks");
    bench::emit_value("overload", v, "discontinuities", double(discont), "count");
    bench::emit_value("overload", v, "flood_bursts_decoded", double(flood_done), "bursts");
    bench::emit_value("overload", v, "flood_bursts_lost", double(flood_lost), "bursts");
    bench::emit_value("overload", v, "normal_before_lost", double(normal1_lost), "bursts");
    bench::emit_value("overload", v, "recovery_ms", recovery_ms, "ms");
    bench::emit_value("overload", v, "normal_after_decoded", double(normal2_bursts_done), "bursts");
    bench::emit_value("overload", v, "normal_after_lost", double(normal2_bursts_lost), "bursts");
    bench::emit_value("overload", v, "normal_after_expected", double(normal2_expected), "bursts");
    bench::emit_value("overload", v, "rx_busy_fraction", work_busy_ms / ((NORMAL1 + FLOOD + NORMAL2) * BLOCK_US / 1000.0), "");
    return 0;
}

// ---- hardening inputs: do the kernels finish, and how much slower, on hostile data?
int harden() {
    constexpr int N = 4096, NT = 125;
    static kern::cf x[N + NT], y[N];
    static float h[NT];
    bench::Rng r;
    for (int k = 0; k < NT; k++) h[k] = (int(r.next() % 2001) - 1000) * 1e-4f;
    struct Case { const char* name; float v; bool random; };
    const float qnan = std::numeric_limits<float>::quiet_NaN(), inf = std::numeric_limits<float>::infinity();
    const Case cases[] = {{"random", 0, true}, {"zero", 0.f, false}, {"saturated_1e30", 1e30f, false},
                          {"inf", inf, false}, {"nan", qnan, false}, {"denormal_1e-40", 1e-40f, false}};
    double ref_s = 0, ref_n = 0;
    for (const Case& c : cases) {
        for (int i = 0; i < N + NT; i++) {
            float a = c.random ? (int(r.next() % 2001) - 1000) * 1e-3f : c.v;
            float b = c.random ? (int(r.next() % 2001) - 1000) * 1e-3f : (i % 3 ? c.v : -c.v);
            x[i] = {a, b};
        }
        auto s = bench::measure([&] { kern::fir_real_scalar(x, y, N, h, NT); bench::sink(y); }, 15, 2);
        bench::emit("harden_fir_scalar", c.name, "125taps_4096", s, N, "outputs");
        if (c.random) ref_s = s.median;
        bench::emit_value("harden_fir_scalar", c.name, "time_over_random", s.median / ref_s, "");
#if defined(__ARM_NEON)
        auto sn = bench::measure([&] { kern::fir_real_neon(&x[0].re, &y[0].re, N, h, NT); bench::sink(y); }, 15, 2);
        bench::emit("harden_fir_neon", c.name, "125taps_4096", sn, N, "outputs");
        if (c.random) ref_n = sn.median;
        bench::emit_value("harden_fir_neon", c.name, "time_over_random", sn.median / ref_n, "");
#endif
    }
    (void)ref_n;
    // Viterbi with extreme soft values (int8 saturation, constant, alternating, random)
    const char* vnames[] = {"random", "all_plus127", "all_minus127", "alternating_127", "zero"};
    double vref = 0;
    for (int c = 0; c < 5; c++) {
        for (int i = 0; i < 2 * VN; i++) {
            int v = c == 0 ? int(r.next() % 255) - 127 : c == 1 ? 127 : c == 2 ? -127 : c == 3 ? (i & 1 ? 127 : -127) : 0;
            vllr[i] = int8_t(v);
        }
        auto s = bench::measure([] { vit(VN); }, 20, 3);
        bench::emit("harden_viterbi", vnames[c], "4000_steps", s, VN, "steps");
        if (c == 0) vref = s.median;
        bench::emit_value("harden_viterbi", vnames[c], "time_over_random", s.median / vref, "");
    }
    return 0;
}
}  // namespace

int main(int argc, char** argv) {
#ifdef HAVE_VITERBI_NEON
    static kern::ViterbiNeonTables nt(T);
    NT = &nt;
#endif
    bench::Rng r;
    for (int i = 0; i < 2 * VN; i++) vllr[i] = int8_t(int(r.next() % 255) - 127);
    mlockall(MCL_CURRENT);  // not MCL_FUTURE: the I/O thread stack would exceed RLIMIT_MEMLOCK (EAGAIN)
    if (argc > 1 && std::strcmp(argv[1], "--harden") == 0) return harden();
    double flood = argc > 1 ? std::atof(argv[1]) : 1.3;
    int rx = argc > 2 ? std::atoi(argv[2]) : 0, io = argc > 3 ? std::atoi(argv[3]) : 1;
    return run(flood, rx, io);
}
