// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Concurrency proxy (task 0061 item 2f, criterion B of docs/cpp-port/performance-budget.md section 5; model: docs/cpp-port/threading-model.md).
// Thread RX (core 0): receiver proxy for N seconds of input. Each "second" = the gated idle second (pffft_fused_gateB: counts in
//   pipeline_proxy.h) plus back-to-back burst decodes for 100 % channel occupancy: burst work scaled to one second of air time,
//   i.e. FS / burst_length = 226 400 / 118 440 = 1.91 bursts per second (carry across seconds), the burst decode being the
//   7936 B 64-QAM 5/6 proxy with the NEON Viterbi (scalar Viterbi if the build has no NEON).
// Thread TX (core 1): burst build 7936 B + ACK build (tx_proxy.h) in a loop.   Threads on cores 2 and 3: busy spin.
// Three phases, same RX work each: RX alone / RX + spinners / RX + TX + spinners. Reported: CPU time of the RX thread per second of
// input (CLOCK_THREAD_CPUTIME_ID) and wall time per second of input, medians over the repetitions; ratio concurrent / alone
// (criterion B: <= 1.10); load of the TX thread. Not a receiver, plain kernels on synthetic data.
// Task 0063 item 3a: fourth phase "tx_adapt" = as concurrent, but the TX thread also runs the 226.4 -> 192 kS/s adapter (ra::run_n, scalar,
//   tx_proxy.h) over the burst and the ACK it has just built (input copied into a staging buffer, copy included in the TX load).
// Usage: bench_concurrent [seconds_of_input=10] [repetitions=3] [rx_core=0] [tx_core=1]; BENCH_QUICK=1: 2 s, 1 repetition.
//   Starts and pins its own threads; the two spinner threads sit on the remaining cores of 0..3. Board with isolcpus=2-3: rx_core 3, tx_core 2.
#include <pthread.h>
#include <sched.h>
#include <unistd.h>
#include <algorithm>
#include <atomic>
#include "bench.h"
#include "tx_proxy.h"
#include "pipeline_proxy.h"

static std::atomic<bool> g_stop{false};
static kern::ViterbiTables* g_T;
static bool g_neon_vit = false, g_neon_fir = false, g_pin = true, g_adapt = false;
static int g_rx_core = 0, g_tx_core = 1, g_spin_cores[2] = {2, 3};

static double thread_cpu_s() {
    timespec ts;
    clock_gettime(CLOCK_THREAD_CPUTIME_ID, &ts);
    return double(ts.tv_sec) + 1e-9 * double(ts.tv_nsec);
}
static void pin_to(int core) {
    if (!g_pin) return;
    cpu_set_t set;
    CPU_ZERO(&set);
    CPU_SET(core, &set);
    pthread_setaffinity_np(pthread_self(), sizeof(set), &set);
}

struct RxArg { int seconds; double cpu = 0, wall = 0; double bursts = 0; };
static double g_credit = 0;
static double g_bursts_per_s = double(tx::FSD) / tx::BURST_LEN;

static double rx_second() {
    double n = 0;
    idle_whole(GATE_B);
    g_credit += g_bursts_per_s;
    while (g_credit >= 1.0) { burst_decode(*g_T, g_neon_vit); g_credit -= 1.0; n += 1; }
    return n;
}
static void* rx_thread(void* p) {
    RxArg* a = (RxArg*)p;
    pin_to(g_rx_core);
    rx_second();  // warm-up (first touch, tables)
    g_credit = 0;
    double c0 = thread_cpu_s(), w0 = bench::now_s();
    for (int i = 0; i < a->seconds; i++) a->bursts += rx_second();
    a->cpu = thread_cpu_s() - c0;
    a->wall = bench::now_s() - w0;
    return nullptr;
}

struct TxArg { double cpu = 0, wall = 0; long builds = 0; };
static void* tx_thread(void* p) {
    TxArg* a = (TxArg*)p;
    pin_to(g_tx_core);
    tx::build_burst<true>();  // warm-up (NEON path only exists on ARM: on x86 the template falls back to scalar)
    double c0 = thread_cpu_s(), w0 = bench::now_s();
    while (!g_stop.load(std::memory_order_relaxed)) {
        if (g_neon_fir) { tx::build_burst<true>(); tx::build_ack<true>(); }
        else { tx::build_burst<false>(); tx::build_ack<false>(); }
        if (g_adapt) {  // the adapter on both waveforms just built: 419 + 32 periods of 240 outputs (input 118 440 + 8 832 samples)
            std::memset(ra::xin, 0, sizeof(kern::cf) * 15);
            std::memcpy(ra::xin + 15, tx::out_burst, sizeof(kern::cf) * tx::BURST_LEN);
            std::memset(ra::xin + 15 + tx::BURST_LEN, 0, sizeof(kern::cf) * 200);
            ra::run_n(ra::xin, ra::yout, 419);
            std::memcpy(ra::xin + 15, tx::out_ack, sizeof(kern::cf) * tx::ACK_LEN);
            std::memset(ra::xin + 15 + tx::ACK_LEN, 0, sizeof(kern::cf) * 200);
            ra::run_n(ra::xin, ra::yout, 32);
        }
        a->builds++;
    }
    a->cpu = thread_cpu_s() - c0;
    a->wall = bench::now_s() - w0;
    return nullptr;
}
static void* spin_thread(void* p) {
    pin_to(*(int*)p);
    volatile unsigned long x = 0;
    while (!g_stop.load(std::memory_order_relaxed)) for (int i = 0; i < 100000; i++) x = x + 1;
    return nullptr;
}

struct PhaseResult { double cpu_per_s, wall_per_s, bursts_per_s; TxArg tx; };
// mode 0: RX alone, 1: RX + spinners, 2: RX + TX + spinners
static PhaseResult run_phase(int mode, int seconds) {
    g_stop = false;
    pthread_t th[4];
    int have[4] = {0, 0, 0, 0};
    g_adapt = (mode == 3);
    TxArg txa;
    RxArg rxa;
    rxa.seconds = seconds;
    if (mode >= 1) for (int i = 0; i < 2; i++) have[2 + i] = pthread_create(&th[2 + i], nullptr, spin_thread, &g_spin_cores[i]) == 0 ? 1 : 0;
    if (mode >= 2) have[1] = pthread_create(&th[1], nullptr, tx_thread, &txa) == 0 ? 1 : 0;
    if (mode >= 1) usleep(200000);
    pthread_create(&th[0], nullptr, rx_thread, &rxa);
    pthread_join(th[0], nullptr);
    g_stop = true;
    for (int i = 1; i < 4; i++) if (have[i]) pthread_join(th[i], nullptr);
    return {rxa.cpu / seconds, rxa.wall / seconds, rxa.bursts / seconds, txa};
}

// small fixed-size sample list (no std::vector: its sort gives ABI notes on the ARM cross compiler)
struct Vec {
    double a[16]; int n = 0;
    void push_back(double v) { if (n < 16) a[n++] = v; }
    bool empty() const { return n == 0; }
    double back() const { return a[n - 1]; }
    const double* begin() const { return a; }
    const double* end() const { return a + n; }
};
static double median(Vec v) { std::sort(v.a, v.a + v.n); return v.a[v.n / 2]; }

int main(int argc, char** argv) {
    int seconds = bench::quick() ? 2 : 10, reps = bench::quick() ? 1 : 3;
    if (argc > 1) seconds = std::atoi(argv[1]);
    if (argc > 2) reps = std::min(16, std::atoi(argv[2]));
    bench::Rng r;
    if (argc > 3) g_rx_core = std::atoi(argv[3]);
    if (argc > 4) g_tx_core = std::atoi(argv[4]);
    for (int c = 0, k = 0; c < 4; c++) if (c != g_rx_core && c != g_tx_core && k < 2) g_spin_cores[k++] = c;
    tx::init();
    ra::init_taps();
    proxy_init_base(r);
    proxy_init_gate(r);
    proxy_init_pffft();
    proxy_init_gated();
    static kern::ViterbiTables T;
    g_T = &T;
#if defined(__ARM_NEON)
    g_neon_fir = true;
#endif
#ifdef HAVE_VITERBI_NEON
    g_neon_vit = true;
#else
    std::fprintf(stderr, "note: no NEON Viterbi / FIR in this build: scalar paths (numbers are not representative)\n");
#endif
    if (sysconf(_SC_NPROCESSORS_ONLN) < 4) {
        g_pin = false;
        std::fprintf(stderr, "note: fewer than 4 cores online: threads are not pinned\n");
    }
    std::fprintf(stderr, "bursts per second of input at 100%% occupancy: %.4f (burst %d samples = %.4f s), %d s x %d repetitions\n",
                 g_bursts_per_s, tx::BURST_LEN, double(tx::BURST_LEN) / tx::FSD, seconds, reps);
    const char* names[4] = {"alone", "spinners", "concurrent", "tx_adapt"};
    Vec cpu[4], wall[4], txiter, txcpu, txiter4, txcpu4;
    for (int rep = 0; rep < reps; rep++)
        for (int m = 0; m < 4; m++) {
            PhaseResult pr = run_phase(m, seconds);
            cpu[m].push_back(pr.cpu_per_s);
            wall[m].push_back(pr.wall_per_s);
            std::fprintf(stderr, "rep %d %-10s rx cpu %.4f s/s wall %.4f s/s bursts/s %.3f", rep, names[m], pr.cpu_per_s, pr.wall_per_s, pr.bursts_per_s);
            if (m >= 2 && pr.tx.builds > 0) {
                Vec& vi = m == 2 ? txiter : txiter4;
                Vec& vc = m == 2 ? txcpu : txcpu4;
                vi.push_back(1e3 * pr.tx.wall / pr.tx.builds);
                vc.push_back(pr.tx.cpu / pr.tx.wall);
                std::fprintf(stderr, "  | tx builds %ld, %.2f ms each, cpu/wall %.3f", pr.tx.builds, vi.back(), vc.back());
            }
            std::fprintf(stderr, "\n");
        }
    for (int m = 0; m < 4; m++) {
        bench::emit_value("concurrent", names[m], "rx_cpu_per_s_of_input", median(cpu[m]), "s/s");
        bench::emit_value("concurrent", names[m], "rx_cpu_per_s_of_input_max", *std::max_element(cpu[m].begin(), cpu[m].end()), "s/s");
        bench::emit_value("concurrent", names[m], "rx_wall_per_s_of_input", median(wall[m]), "s/s");
    }
    bench::emit_value("concurrent", "ratio", "concurrent_over_alone_cpu", median(cpu[2]) / median(cpu[0]), "x");
    bench::emit_value("concurrent", "ratio", "concurrent_over_alone_cpu_worst_rep", *std::max_element(cpu[2].begin(), cpu[2].end()) / median(cpu[0]), "x");
    bench::emit_value("concurrent", "ratio", "spinners_over_alone_cpu", median(cpu[1]) / median(cpu[0]), "x");
    bench::emit_value("concurrent", "ratio", "concurrent_over_alone_wall", median(wall[2]) / median(wall[0]), "x");
    if (!txiter.empty()) {
        double it = median(txiter) * 1e-3;  // burst build + ACK build, wall, with RX and spinners running
        bench::emit_value("concurrent", "tx", "burst_plus_ack_build_ms", 1e3 * it, "ms");
        bench::emit_value("concurrent", "tx", "cpu_over_wall_of_loop", median(txcpu), "1");
        bench::emit_value("concurrent", "tx", "load_at_100pct_occupancy", it / (double(tx::BURST_LEN) / tx::FSD), "core fraction");
    }
    if (!txiter4.empty()) {  // task 0063 item 3a: same with the 226.4 -> 192 kS/s adapter in the TX thread
        double it = median(txiter4) * 1e-3;
        bench::emit_value("concurrent", "ratio", "tx_adapt_over_alone_cpu", median(cpu[3]) / median(cpu[0]), "x");
        bench::emit_value("concurrent", "ratio", "tx_adapt_over_alone_cpu_worst_rep", *std::max_element(cpu[3].begin(), cpu[3].end()) / median(cpu[0]), "x");
        bench::emit_value("concurrent", "tx_adapt", "burst_plus_ack_build_ms", 1e3 * it, "ms");
        bench::emit_value("concurrent", "tx_adapt", "cpu_over_wall_of_loop", median(txcpu4), "1");
        bench::emit_value("concurrent", "tx_adapt", "load_at_100pct_occupancy", it / (double(tx::BURST_LEN) / tx::FSD), "core fraction");
    }
    bench::emit_value("concurrent", "info", "rx_core", g_rx_core, "core");
    bench::emit_value("concurrent", "info", "tx_core", g_tx_core, "core");
    bench::emit_value("concurrent", "info", "bursts_per_s_of_input", g_bursts_per_s, "1/s");
    bench::emit_value("concurrent", "info", "seconds_of_input", seconds, "s");
    return 0;
}
