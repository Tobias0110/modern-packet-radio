// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Task 0076 item 4, whole-receiver case (criterion A1 of docs/cpp-port/performance-budget.md section 5; thread layout of docs/cpp-port/threading-model.md
// section 2 / 2b): the RX core thread of the product with the REAL C++ modules, fed with a device-rate stream at 100 % channel occupancy. Core 3 carries the idle
// chain and the decode together (this program's RX thread), the TX thread builds bursts on core 2 with an I/O proxy (a copy loop, FIFO 80), a modest load runs on
// cores 0 and 1 (the neighbours of image/nanopi/jitter-matrix.md step 8a). Nothing is transmitted, no device is used, nothing is written but the log.
//
//   a1_bench [--cases LIST] [--span S] [--lead S] [--tail S] [--device-rate HZ] [--block N] [--scan-ms MS] [--gate off|B|D] [--seed-index K | --noise-file F.iq32]
//            [--cfo HZ] [--cap S] [--fast] [--rx-core N] [--rx-fifo P] [--tx-core N] [--tx-fifo P] [--io-fifo P] [--load-cores LIST] [--load-duty D]
//     LIST: comma separated cases, MODE:BYTES:RATE[r] (ladder mode 0..10, user bytes 1..7936 or "max" = the largest size whose burst fits the 3 s burst limit,
//           payload rate index 0 / 1 / 2) or "idle" (noise only: criterion 1 with adapter and blanker). A trailing "r" is the sensitivity variant (a lost ACK per
//           exchange: the data burst is sent twice, the share of expensive bursts is doubled).
//           Default: idle, modes 0 / 6 / 10 x 7936 / 2048 / 512 B at rate 0, 0:1:0 and 10:1:0 (smallest burst), 10:max:1, 10:max:2, and the sensitivity lines of
//           10:7936:0, 10:512:0, 6:2048:0, 0:7936:0. Bursts longer than 3 s are skipped with a message.
//   The stream (per case): lead seconds of noise, then n exchanges back to back (data burst, 14.2 ms turn-around, header-only ACK burst, exchange = burst + 53.25 ms,
//     tnc/airtime.py; no further gap = 100 % occupancy) made by the C++ TX (BurstBuilder, natural scale, Es/N0 35 dB, carrier offset --cfo, default 2000 Hz for the
//     data burst and -1500 Hz for the ACK), over xorshift noise (idle_bench: --seed-index K as there, 183 / 0 / 195 = 12 / 27 / 31 power edges per second) or a
//     recorded noise file at 226.4 kS/s (complex float32), then converted to the device rate by a polyphase windowed-sinc resampler of this tool (16 taps per phase,
//     the design of the RX adapter, other direction), then tail seconds of noise. n = max(2, ceil(span / exchange)).
//   The RX thread (the receiver, per block of --block device samples, default RX_BLOCK_DEFAULT = 1024 = 5.3 ms at 192 kS/s; 4096 until task 0092): RateAdapter -> Blanker (its output is the stream
//     that goes on) -> FusedFilter -> every --scan-ms (default RX_SCAN_MS_DEFAULT = 10 ms, a window of S + 2 W z samples plus 4096 samples of look-ahead) PowerEdges -> per owned edge
//     (an edge inside a burst already being decoded is skipped: busy rule) ranking -> gate -> BurstSearch::search_ranked -> merge -> candidate. A candidate is decoded
//     as soon as its header is in the stream (Demodulator::demodulate on the stream so far: a header-only burst is final, a burst with a payload comes back truncated
//     with the header = the PROBE, which gives the burst end), the full call follows when the whole burst is in the stream; the probe is counted separately.
//   Pacing: default REAL TIME: block k is available at t0 + (k + 1) B / rate (what the I/O thread delivers into the ring), the thread sleeps until then; the
//     backlog of block k is (time its processing ends) - (time it was available) in seconds of stream, the number the 0.5 s cap of threading-model.md section 5 is
//     about. --fast: no sleeping, the same queue model on a virtual clock (a block starts at max(virtual now, availability), the virtual clock advances by the thread CPU
//     time of the block): the same lag numbers if nothing else disturbs the thread, deterministic and quick; for PC development.
//   Measured per case: thread CPU time of the RX thread by category (adapter, blanker, filter, edges, rank + gate, search = the idle chain; probe, demod data,
//     demod ACK, demod failed = the decode), as core fractions: idle chain over the stream seconds after the lead, decode over the occupancy window n x exchange
//     (A1 = both added), the thread CPU over the wall time as a cross check; the worst and the percentile lag, blocks above the cap, decoded against sent (all must
//     decode), decode latency (end of burst in the stream -> decode done), TX thread CPU / I/O thread wake-up lateness. One "RESULT {...}" JSON line per case.
// Task 0077 (docs/cpp-port/threading-model.md 2c, performance-budget.md row A1 / Update 65):
//   DECODE WORKER (default; --worker-core -1 restores the single-thread mode of task 0076): the RX thread (core 3) keeps adapter, blanker, filter, edges, ranking,
//     gate, search and the header PROBE (its own small Demodulator instance: header, burst end, a payload is "too long" for it or truncated); when the whole burst is in the
//     stream it copies the samples the decoder reads (burst + look-behind of the refine window + RX_PAD + margin) into a slot of a preallocated pool and queues it; the worker
//     thread (--worker-core N default 2, --worker-policy other|nice:N|fifo:P) takes the bursts in order and calls Demodulator::demodulate on the copy (same function, same
//     samples: same results). The queue (transceiver/burst_queue.h, plain class; the mutex and the condition variable are this tool's): --queue-wait W bursts waiting (default 1)
//     besides the one in decode; on a push to a full queue the oldest burst that has not started is dropped and counted (burst_dropped_busy), the one in decode never. A
//     header-only burst (ACK) is final at the probe and stays on the RX thread; a payload burst that the probe instance decodes whole (payload segment <= 4096 samples) too.
//   ACK build: after a decoded data burst the decoding thread posts an ACK request, the TX thread (core 2) builds the ACK (burst build + adapter proxy) right after; the data
//     bursts of the test's own sender stay on the exchange clock, so the number of builds per exchange is unchanged.
//   LOAD (the one definition): per core, the CPU time of all test threads on that core in the measured window divided by the wall time of the window (end of the lead to end
//     of the tail), one clock; the CPU clocks of all threads (pthread_getcpuclockid) are read by the RX thread at the window start and end. RT load per second: a monitor thread
//     (--monitor-core, FIFO 80 when granted) reads the same CPU clocks once per second (at the end of the lead + j s) and sums the CPU time of the threads that actually run
//     SCHED_FIFO per core; the maximum over the intervals inside the window is rt_second_max (cores 2 and 3, limit 0.95). cpu_second_max is the same for all threads
//     (meaningful where FIFO is refused). a1_sum_old = the former idle + decode sum (two denominators), history only.
// Exit 0 when every case decoded everything, 1 otherwise, 2 usage.
#include <pthread.h>
#include <sched.h>
#include <time.h>
#include <unistd.h>

#include <atomic>
#include <cerrno>
#include <cmath>
#include <complex>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <utility>

#include <sys/resource.h>
#include <sys/syscall.h>

#include "base/buffer.h"
#include "base/pointers.h"
#include "base/span.h"
#include "dsp/fft.h"
#include "dsp/rate_adapter.h"
#include "dsp/rate_adapter_kernel.h"
#include "frame/crc.h"
#include "frame/header.h"
#include "modem_constants.h"
#include "rx/blanker.h"
#include "rx/blanker_kernel.h"
#include "rx/demodulator.h"
#include "rx/fused_filter.h"
#include "rx/idle_kernel.h"
#include "rx/idle_search.h"
#include "rx/power_edges.h"
#include "rx/refine.h"
#include "rx/search.h"
#include "tx/burst.h"
#include "tx_inputs.h"
#include "must.h"
#include "dsp/tx_rate_adapter.h"
#include "rx_env.h"
#include "transceiver/ack_request_queue.h"
#include "transceiver/burst_queue.h"
#include "transceiver/decode_queue.h"
#include "transceiver/decode_worker.h"
#include "transceiver/event_queue.h"
#include "transceiver/rx_stage.h"

using namespace modem;
using namespace modem_tool;

namespace {

typedef std::complex<float> Cf;

constexpr double PI = 3.14159265358979323846;
constexpr double TA_S = 0.0142;                   // tnc/airtime.py: all turn-arounds of one exchange are 14.2 ms before the ACK ...
constexpr double ACK_SLOT_S = 0.03905;            // ... and the ACK slot is 39.05 ms: exchange = burst + 53.25 ms
constexpr double RETRY_GAP_S = 0.0582;            // sensitivity variant: the sender waits TA + ACK + 5 ms margin for the ACK that never comes, then repeats
constexpr double MAX_BURST_S = 3.0;               // ADR 0026
constexpr double LAG_BIN_S = 0.01;
constexpr int32_t LAG_BINS = 600;

double mono_s() {
    timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return static_cast<double>(ts.tv_sec) + 1e-9 * static_cast<double>(ts.tv_nsec);
}

double thread_cpu_s() {
    timespec ts;
    clock_gettime(CLOCK_THREAD_CPUTIME_ID, &ts);
    return static_cast<double>(ts.tv_sec) + 1e-9 * static_cast<double>(ts.tv_nsec);
}

void sleep_until(double t) {
    timespec ts;
    ts.tv_sec = static_cast<time_t>(t);
    ts.tv_nsec = static_cast<long>((t - static_cast<double>(ts.tv_sec)) * 1e9);
    while (clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &ts, nullptr) == EINTR) {
    }
}

double max_d(double a, double b) { return a > b ? a : b; }

// ---------------------------------------------------------------- options

struct Options {
    const char* cases = nullptr;
    double span = 8.0, lead = 1.0, tail = -1.0, cfo = 2000.0, cap = 0.5, scan_ms = RX_SCAN_MS_DEFAULT, load_duty = 0.5;
    int32_t device_rate = 192000, block = RX_BLOCK_DEFAULT, seed_index = 183;
    IdleGateKind gate = IdleGateKind::B;
    const char* gate_name = "B";
    const char* noise_file = nullptr;
    bool fast = false;
    int32_t rx_core = -1, rx_fifo = 0, tx_core = -1, tx_fifo = 70, io_fifo = 80;
    int32_t load_cores[8];
    int32_t n_load = 0;
    // task 0077: decode worker (core -1: the old single-thread mode, the RX thread decodes), its scheduling (policy 0 other / 1 fifo), the queue, the RT-second monitor
    int32_t worker_core = 2, worker_policy = 0, worker_nice = 0, worker_fifo = 0, queue_wait = 1, monitor_core = -1;
    const char* worker_policy_name = "other";
    bool worker_explicit = false;
    double worker_extra_ms = 0.0;   // test hook: the worker sleeps this long after every decode (makes the queue fill: drop path under TSan / ASan); 0 in every measurement
};

const char* const DEFAULT_CASES =
    "idle,10:7936:0,10:2048:0,10:512:0,10:1:0,6:7936:0,6:2048:0,6:512:0,0:7936:0,0:2048:0,0:512:0,0:1:0,10:max:1,10:max:2,"
    "10:7936:0r,10:512:0r,6:2048:0r,0:7936:0r";

struct CaseSpec {
    bool idle;
    int32_t mode, bytes, rate;
    bool retry;
};

// ---------------------------------------------------------------- noise, resampler

struct Noise {
    uint32_t s;
    double scale;   // per component, applied to the unit noise
};

float draw(Noise& n) {
    n.s ^= n.s << 13;
    n.s ^= n.s >> 17;
    n.s ^= n.s << 5;
    return static_cast<float>(static_cast<int32_t>(n.s)) / 2147483648.0f;   // uniform -1 .. 1, variance 1/3 (idle_bench noise)
}

Cf next_noise(Noise& n) {
    const float re = draw(n);
    const float im = draw(n);
    return Cf(static_cast<float>(n.scale) * re, static_cast<float>(n.scale) * im);
}

// ---------------------------------------------------------------- the stream of one case

struct Sent {
    int32_t kind;      // 0 data, 1 ACK
    int32_t seq;
    int64_t start;     // core sample index of the first sample of the burst
    int64_t samples;
};

struct Stream {   // the numbers of one case's stream (the buffers are made by run_case from them)
    int64_t n_dev;
    int64_t n_core;
    int32_t n_sent;
    int32_t n_ex;
    int64_t period;          // core samples per exchange
    int64_t burst_len, ack_len;
    int32_t n_data_sent, n_ack_sent, per_ex;
    int64_t occupancy_samples;   // n_ex x period
    double lead_s, tail_s;
};

void make_header(Header& h, bool data, int32_t seq) {
    h = header_defaults();
    h.type = data ? TYPE_DATA : TYPE_ACK;
    h.dest = AddressHash(0x1234);
    h.seq = static_cast<uint16_t>(seq);
    h.ack = data ? 0 : 1;
    h.sinr = 120;
    const uint8_t call_a[6] = {'O', 'E', '3', 'T', 'E', 'C'};
    const uint8_t call_b[6] = {'O', 'E', '3', 'A', 'B', 'C'};
    if (header_set_source(h, Span<const uint8_t>(data ? call_a : call_b, 6)).is_error())
        fprintf(stderr, "a1_bench: callsign\n");
}

// adds a burst rotated by cfo_hz at core index start into comp (n_core samples)
void add_burst(Buffer<Cf>& comp, int64_t n_core, const Buffer<Cf>& burst, int64_t n, int64_t start, double cfo_hz) {
    for (int64_t i = 0; i < n; i++) {
        const int64_t at = start + i;
        if (at < 0 || at >= n_core)
            continue;
        const double ang = 2.0 * PI * cfo_hz * static_cast<double>(i) / FS;
        const Cf s = burst[i];
        const double c = std::cos(ang), sn = std::sin(ang);
        comp[at] += Cf(static_cast<float>(s.real() * c - s.imag() * sn), static_cast<float>(s.real() * sn + s.imag() * c));
    }
}

// the numbers of the stream of a case: burst lengths, exchange period, number of exchanges, stream length
void plan_stream(const Options& opt, const CaseSpec& cs, const TxRateAdapter& rs, Stream& st) {
    BurstBuilder builder = must(BurstBuilder::create(cs.idle ? 1 : cs.bytes, KAISER_BETA));
    st.burst_len = 0;
    st.ack_len = must(builder.burst_length(false, 0, 0, 1));
    int64_t period = 0;
    st.per_ex = 0;
    if (!cs.idle) {
        st.burst_len = must(builder.burst_length(true, cs.mode, cs.rate, cs.bytes));
        period = st.burst_len + static_cast<int64_t>(std::llround((TA_S + ACK_SLOT_S) * FS));
        st.per_ex = 1;
        if (cs.retry) {
            period += st.burst_len + static_cast<int64_t>(std::llround(RETRY_GAP_S * FS));
            st.per_ex = 2;
        }
    }
    st.period = period;
    const double period_s = static_cast<double>(period) / FS;
    st.n_ex = cs.idle ? 0 : static_cast<int32_t>(std::ceil(opt.span / period_s));
    if (!cs.idle && st.n_ex < 2)
        st.n_ex = 2;
    st.lead_s = opt.lead;
    st.tail_s = opt.tail >= 0.0 ? opt.tail : 1.0 + static_cast<double>(st.burst_len) / FS;
    st.occupancy_samples = static_cast<int64_t>(st.n_ex) * period;
    st.n_core = static_cast<int64_t>(std::llround(st.lead_s * FS)) + (cs.idle ? static_cast<int64_t>(std::llround(opt.span * FS)) : st.occupancy_samples) +
                static_cast<int64_t>(std::llround(st.tail_s * FS));
    st.n_sent = st.n_ex * (st.per_ex + 1);
    st.n_data_sent = st.n_ex * st.per_ex;
    st.n_ack_sent = st.n_ex;
    st.n_dev = (st.n_core - 64) * rs.up() / rs.down();
}

bool fill_stream(const Options& opt, const CaseSpec& cs, const TxRateAdapter& rs, const Buffer<Cf>& noise_file, const Stream& st, Buffer<Cf>& dev, Buffer<Sent>& sent,
                 Buffer<uint32_t>& crc) {
    const double sigma = std::sqrt(0.5 / 3162.0 / 2.0);   // Es/N0 35 dB as demod_bench: per component, on the payload symbol energy 0.5
    BurstBuilder builder = must(BurstBuilder::create(cs.idle ? 1 : cs.bytes, KAISER_BETA));
    const int64_t period = st.period;
    const int32_t per_ex = st.per_ex;
    const int64_t lead = static_cast<int64_t>(std::llround(st.lead_s * FS));
    Buffer<Cf> comp = must(Buffer<Cf>::create(st.n_core));
    Noise noise;
    noise.s = 12345u + 7919u * static_cast<uint32_t>(opt.seed_index);
    noise.scale = sigma * std::sqrt(3.0);   // unit noise: uniform -1 .. 1, variance 1/3 per component
    double file_scale = 1.0;
    if (opt.noise_file != nullptr) {   // recorded noise: scaled to the same complex noise power 2 sigma^2
        double p = 0.0;
        for (ptrdiff_t i = 0; i < noise_file.size(); i++)
            p += static_cast<double>(std::norm(noise_file[i]));
        p /= static_cast<double>(noise_file.size());
        file_scale = sigma * std::sqrt(2.0 / p);
    }
    ptrdiff_t file_pos = 0;
    for (int64_t i = 0; i < st.n_core; i++) {
        if (opt.noise_file != nullptr) {
            const Cf v = noise_file[file_pos];
            file_pos = file_pos + 1 == noise_file.size() ? 0 : file_pos + 1;
            comp[i] = Cf(static_cast<float>(file_scale) * v.real(), static_cast<float>(file_scale) * v.imag());
        } else {
            comp[i] = next_noise(noise);
        }
    }
    if (!cs.idle) {
        Buffer<Cf> burst = must(Buffer<Cf>::create(st.burst_len > st.ack_len ? st.burst_len : st.ack_len));
        Buffer<uint8_t> user = must(Buffer<uint8_t>::create(cs.bytes));
        int32_t ns = 0;
        for (int32_t k = 0; k < st.n_ex; k++) {
            const int64_t s0 = lead + static_cast<int64_t>(k) * period;
            modem_test::fill_user_gen(1000u + static_cast<uint32_t>(k), user.span());
            crc[k] = crc32_zlib(user.const_span());
            Header h;
            make_header(h, true, k);
            auto built = builder.build_burst(h, true, cs.mode, cs.rate, user.const_span(), burst_render_defaults(), burst.slice(0, static_cast<ptrdiff_t>(st.burst_len)));
            if (built.is_error()) {
                fprintf(stderr, "a1_bench: data burst: %s\n", built.error().message().chars());
                return false;
            }
            for (int32_t r = 0; r < per_ex; r++) {
                const int64_t at = s0 + static_cast<int64_t>(r) * (st.burst_len + static_cast<int64_t>(std::llround(RETRY_GAP_S * FS)));
                add_burst(comp, st.n_core, burst, st.burst_len, at, opt.cfo);
                sent[ns++] = Sent{0, k, at, st.burst_len};
            }
            make_header(h, false, k);
            auto b2 = builder.build_burst(h, false, 0, 0, Span<const uint8_t>(), burst_render_defaults(), burst.slice(0, static_cast<ptrdiff_t>(st.ack_len)));
            if (b2.is_error()) {
                fprintf(stderr, "a1_bench: ACK burst: %s\n", b2.error().message().chars());
                return false;
            }
            const int64_t at = s0 + static_cast<int64_t>(per_ex - 1) * (st.burst_len + static_cast<int64_t>(std::llround(RETRY_GAP_S * FS))) + st.burst_len +
                               static_cast<int64_t>(std::llround(TA_S * FS));
            add_burst(comp, st.n_core, burst, st.ack_len, at, -0.75 * opt.cfo);
            sent[ns++] = Sent{1, k, at, st.ack_len};
        }
    }
    rs.resample(comp.const_span().slice(0, st.n_core), 0, dev.span().slice(0, st.n_dev));
    return true;
}

// ---------------------------------------------------------------- threads: TX neighbour, I/O proxy, load, decode worker, monitor

struct Ring {
    Buffer<Cf> buf;
    std::atomic<int64_t> head, tail;   // consumer, producer (absolute counts)
};

// mutex (priority inheritance where the system grants it: a SCHED_OTHER holder is boosted when a FIFO thread waits for it) + condition variable on the monotonic clock
struct Lock {
    pthread_mutex_t m;
    pthread_cond_t c;
};

void lock_init(Lock& l) {
    pthread_mutexattr_t ma;
    pthread_mutexattr_init(&ma);
    pthread_mutexattr_setprotocol(&ma, PTHREAD_PRIO_INHERIT);
    pthread_mutex_init(&l.m, &ma);
    pthread_mutexattr_destroy(&ma);
    pthread_condattr_t ca;
    pthread_condattr_init(&ca);
    pthread_condattr_setclock(&ca, CLOCK_MONOTONIC);
    pthread_cond_init(&l.c, &ca);
    pthread_condattr_destroy(&ca);
}

void lock_destroy(Lock& l) {
    pthread_cond_destroy(&l.c);
    pthread_mutex_destroy(&l.m);
}

void cond_wait_until(Lock& l, double t) {   // the mutex is held; wakes at the absolute monotonic time t (or earlier)
    timespec ts;
    ts.tv_sec = static_cast<time_t>(t);
    ts.tv_nsec = static_cast<long>((t - static_cast<double>(ts.tv_sec)) * 1e9);
    pthread_cond_timedwait(&l.c, &l.m, &ts);
}

constexpr int32_t ACK_Q = 64;

struct Shared {
    std::atomic<int32_t> stop;
    double t0;   // CLOCK_MONOTONIC time of the start of the stream
    // ACK requests: the decode (RX thread or decode worker) asks the TX thread for the ACK build right after a data burst is decoded
    Lock ack_lock;
    int64_t ack_head, ack_tail;
    double ack_t[ACK_Q];
    bool tx_active;
};

// per thread of the test: placement as granted, CPU clock for the load numbers (read from other threads), core for the per-core sums
struct ThreadInfo {
    pthread_t th;
    clockid_t clk;
    int32_t core;                 // the core asked for (-1: not pinned)
    std::atomic<int32_t> ready;   // set by the thread when placed
    bool rt_granted;              // SCHED_FIFO / SCHED_RR in effect
    bool placement_ok;
    char info[200];
    const char* name;
};

void thread_info_start(ThreadInfo& ti, int32_t core, const char* name) {
    ti.core = core;
    ti.name = name;
    ti.rt_granted = false;
    ti.placement_ok = true;
    ti.info[0] = 0;
    ti.ready.store(0);
    ti.clk = 0;
}

struct TxCtx {
    NonNull<const Options> opt;
    CaseSpec cs;
    NonNull<Shared> shared;
    NonNull<Ring> ring;
    NonNull<const TxRateAdapter> rs;
    double period_s;
    double lead_s;
    ThreadInfo ti;
    double cpu_s;
    int64_t exchanges, acks, overflow_samples;
    double data_sum_s, data_max_s, ack_sum_s, ack_max_s;   // build CPU seconds (burst build + adapter proxy) per data burst / per ACK
    double ack_delay_sum_s, ack_delay_max_s;               // wall time from the ACK request (decode done) to the end of the ACK build
};

struct IoCtx {
    NonNull<const Options> opt;
    NonNull<Shared> shared;
    NonNull<Ring> ring;
    ThreadInfo ti;
    double cpu_s, max_late_s;
    int64_t wakes, late_1ms, late_5ms, underruns;
    int32_t hist[301];   // lateness in 0.1 ms bins, the last bin = 30 ms and above
};

struct LoadCtx {
    int32_t core;
    double duty;
    Nullable<Shared> shared;   // set after the zero state of the array of contexts
    ThreadInfo ti;
    double cpu_s;
};

void describe_self(Span<char> out) {
    cpu_set_t cs;
    CPU_ZERO(&cs);
    char cpus[64] = "";
    if (sched_getaffinity(0, sizeof cs, &cs) == 0) {
        size_t used = 0;
        for (int32_t c = 0; c < CPU_SETSIZE && used + 8 < sizeof cpus; c++)
            if (CPU_ISSET(c, &cs))
                used += static_cast<size_t>(snprintf(cpus + used, sizeof cpus - used, "%s%d", used == 0 ? "" : ",", c));
    }
    const int pol = sched_getscheduler(0);
    sched_param sp;
    sp.sched_priority = 0;
    sched_getparam(0, &sp);
    errno = 0;
    const int nice_v = getpriority(PRIO_PROCESS, 0);   // Linux: the calling thread
    snprintf(out.data(), static_cast<size_t>(out.size()), "cpus %s, %s priority %d nice %d", cpus, pol == SCHED_FIFO ? "SCHED_FIFO" : (pol == SCHED_RR ? "SCHED_RR" : (pol == SCHED_OTHER ? "SCHED_OTHER" : "other")),
             sp.sched_priority, nice_v);
}

// pin the calling thread to `core` (>= 0) and set SCHED_FIFO `fifo` (> 0) / SCHED_OTHER with nice `nice_v` (fifo == 0 and `other` true); failures are printed, not fatal;
// returns true when everything asked for was granted
bool place_self(int32_t core, int32_t fifo, bool other, const char* who, int32_t nice_v = 0) {
    bool ok = true;
    if (core >= 0) {
        cpu_set_t cs;
        CPU_ZERO(&cs);
        CPU_SET(core, &cs);
        if (sched_setaffinity(0, sizeof cs, &cs) != 0) {
            fprintf(stderr, "a1_bench: %s: sched_setaffinity(%d) failed\n", who, core);
            ok = false;
        }
    }
    if (fifo > 0) {
        sched_param sp;
        memset(&sp, 0, sizeof sp);
        sp.sched_priority = fifo;
        if (sched_setscheduler(0, SCHED_FIFO, &sp) != 0) {
            rlimit rl;
            getrlimit(RLIMIT_RTPRIO, &rl);
            fprintf(stderr, "a1_bench: %s: SCHED_FIFO %d refused (rtprio limit %ld)\n", who, fifo, static_cast<long>(rl.rlim_cur));
            ok = false;
        }
    } else if (other) {
        sched_param sp;
        memset(&sp, 0, sizeof sp);
        sched_setscheduler(0, SCHED_OTHER, &sp);
        if (setpriority(PRIO_PROCESS, 0, nice_v) != 0) {
            fprintf(stderr, "a1_bench: %s: nice %d refused (%s)\n", who, nice_v, strerror(errno));
            ok = false;
        }
    }
    return ok;
}

void thread_ready(ThreadInfo& ti, bool placement_ok) {
    ti.placement_ok = placement_ok;
    // task 0077: a thread that did not ask for a core but inherited a single-core affinity (the RX thread under board_placement.sh: core 3) is booked on
    // that core, so that load_core and the RT second of that core count it (before this fix it was booked as "unpinned")
    if (ti.core < 0) {
        cpu_set_t set;
        CPU_ZERO(&set);
        if (sched_getaffinity(0, sizeof set, &set) == 0 && CPU_COUNT(&set) == 1) {
            for (int32_t c = 0; c < 8; c++)
                if (CPU_ISSET(c, &set))
                    ti.core = c;
        }
    }
    describe_self(Span<char>(ti.info, static_cast<ptrdiff_t>(sizeof ti.info)));
    const int pol = sched_getscheduler(0);
    ti.rt_granted = pol == SCHED_FIFO || pol == SCHED_RR;
    ti.ready.store(1);
}

// the RX thread asks the TX thread (core 2) for the ACK build of a burst it has decoded
void request_ack(Shared& sh) {
    if (!sh.tx_active)
        return;
    pthread_mutex_lock(&sh.ack_lock.m);
    if (sh.ack_head - sh.ack_tail < ACK_Q)
        sh.ack_t[sh.ack_head++ % ACK_Q] = mono_s();
    pthread_mutex_unlock(&sh.ack_lock.m);
    pthread_cond_signal(&sh.ack_lock.c);
}

// one burst build + the 226.4 -> 192 adapter proxy + the write into the TX ring; returns the CPU seconds
bool tx_emit(TxCtx& c, BurstBuilder& builder, Buffer<Cf>& burst, Buffer<Cf>& dev, const Buffer<uint8_t>& user, bool data, int32_t blen, int32_t alen, int64_t seq) {
    const NonNull<const CaseSpec> cs(c.cs);
    Header h;
    const int32_t n = data ? blen : alen;
    make_header(h, data, static_cast<int32_t>(seq & 0xFFFF));
    auto built = builder.build_burst(h, data, cs->mode, cs->rate, data ? user.const_span() : Span<const uint8_t>(), burst_render_defaults(), burst.slice(0, n));
    if (built.is_error())
        return false;
    const int64_t n_dev = c.rs->output_length(n);
    c.rs->resample(burst.const_span().slice(0, n), 0, dev.span().slice(0, n_dev));
    const int64_t tail = c.ring->tail.load(std::memory_order_relaxed);
    const int64_t head = c.ring->head.load(std::memory_order_acquire);
    const int64_t cap = c.ring->buf.size();
    if (tail + n_dev - head > cap) {
        c.overflow_samples += n_dev;
        return true;
    }
    for (int64_t i = 0; i < n_dev; i++)
        c.ring->buf[static_cast<ptrdiff_t>((tail + i) % cap)] = dev[i];
    c.ring->tail.store(tail + n_dev, std::memory_order_release);
    return true;
}

// The TX thread builds the data bursts of the test's own sender on the exchange clock (the product's TX instance at 100 % occupancy) and, since task 0077, the ACK of
// a received data burst right after the decode asked for it (request_ack): the number of builds per exchange is the same as before (one data burst, one ACK).
void* tx_main(void* arg) {
    const NonNull<TxCtx> c = NonNull<TxCtx>::from_pointer(static_cast<TxCtx*>(arg));
    thread_ready(c->ti, place_self(c->opt->tx_core, c->opt->tx_fifo, false, "tx thread"));
    const NonNull<const CaseSpec> cs(c->cs);
    BurstBuilder builder = must(BurstBuilder::create(cs->idle ? 1 : cs->bytes, KAISER_BETA));
    const int32_t blen = cs->idle ? 0 : must(builder.burst_length(true, cs->mode, cs->rate, cs->bytes));
    const int32_t alen = must(builder.burst_length(false, 0, 0, 1));
    Buffer<Cf> burst = must(Buffer<Cf>::create(blen > alen ? blen : alen));
    Buffer<Cf> dev = must(Buffer<Cf>::create(c->rs->output_length(blen > alen ? blen : alen)));
    Buffer<uint8_t> user = must(Buffer<uint8_t>::create(cs->idle ? 1 : cs->bytes));
    modem_test::fill_user_gen(77u, user.span());
    const NonNull<Shared> sh = c->shared;
    c->cpu_s = 0.0;
    c->exchanges = c->acks = 0;
    c->overflow_samples = 0;
    c->data_sum_s = c->data_max_s = c->ack_sum_s = c->ack_max_s = 0.0;
    c->ack_delay_sum_s = c->ack_delay_max_s = 0.0;
    const double cpu_start = thread_cpu_s();
    if (cs->idle) {
        while (sh->stop.load() == 0)
            usleep(20000);
        c->cpu_s = thread_cpu_s() - cpu_start;
        return nullptr;
    }
    double due = sh->t0 + c->lead_s;
    int64_t k = 0, ack_seq = 0;
    while (sh->stop.load() == 0) {
        int32_t what = 0;   // 1 data burst due, 2 ACK requested
        double req_t = 0.0;
        pthread_mutex_lock(&sh->ack_lock.m);
        while (sh->stop.load() == 0) {
            if (sh->ack_tail < sh->ack_head) {   // the ACK goes first: it answers a burst that has been decoded already
                req_t = sh->ack_t[sh->ack_tail++ % ACK_Q];
                what = 2;
                break;
            }
            const double now = mono_s();
            if (now >= due) {
                what = 1;
                break;
            }
            cond_wait_until(sh->ack_lock, due < now + 0.02 ? due : now + 0.02);
        }
        pthread_mutex_unlock(&sh->ack_lock.m);
        if (what == 0)
            break;
        const double c0 = thread_cpu_s();
        if (what == 1) {
            due += c->period_s;
            if (!tx_emit(c.ref(), builder, burst, dev, user, true, blen, alen, k))
                break;
            const double dt = thread_cpu_s() - c0;
            c->data_sum_s += dt;
            c->data_max_s = max_d(c->data_max_s, dt);
            c->exchanges++;
            k++;
        } else {
            if (!tx_emit(c.ref(), builder, burst, dev, user, false, blen, alen, ack_seq++))
                break;
            const double dt = thread_cpu_s() - c0;
            c->ack_sum_s += dt;
            c->ack_max_s = max_d(c->ack_max_s, dt);
            c->acks++;
            const double delay = mono_s() - req_t;
            c->ack_delay_sum_s += delay;
            c->ack_delay_max_s = max_d(c->ack_delay_max_s, delay);
        }
    }
    c->cpu_s = thread_cpu_s() - cpu_start;
    return nullptr;
}

// the I/O thread proxy: wakes every 128 frames at the device rate and copies what the TX ring holds (zeros when it is empty) into a sink; the wake-up lateness is
// what step 8a of the jitter matrix measured for the real I/O thread (this one has no I2S behind it)
void* io_main(void* arg) {
    const NonNull<IoCtx> c = NonNull<IoCtx>::from_pointer(static_cast<IoCtx*>(arg));
    thread_ready(c->ti, place_self(c->opt->tx_core, c->opt->io_fifo, false, "io thread"));
    const int32_t frames = 128;
    const double period = static_cast<double>(frames) / static_cast<double>(c->opt->device_rate);
    Buffer<Cf> sink = must(Buffer<Cf>::create(frames));
    c->cpu_s = 0.0;
    c->max_late_s = 0.0;
    c->wakes = c->late_1ms = c->late_5ms = c->underruns = 0;
    for (int32_t i = 0; i <= 300; i++)
        c->hist[i] = 0;
    const double cpu_start = thread_cpu_s();
    float acc = 0.0f;
    const int64_t cap = c->ring->buf.size();
    for (int64_t k = 1; c->shared->stop.load() == 0; k++) {
        const double due = c->shared->t0 + static_cast<double>(k) * period;
        sleep_until(due);
        const double late = mono_s() - due;
        c->wakes++;
        c->max_late_s = max_d(c->max_late_s, late);
        if (late > 0.001)
            c->late_1ms++;
        if (late > 0.005)
            c->late_5ms++;
        int32_t bin = static_cast<int32_t>(late * 1e4);
        c->hist[bin < 0 ? 0 : (bin > 300 ? 300 : bin)]++;
        const int64_t head = c->ring->head.load(std::memory_order_relaxed);
        const int64_t tail = c->ring->tail.load(std::memory_order_acquire);
        int64_t n = tail - head;
        if (n > frames)
            n = frames;
        for (int64_t i = 0; i < n; i++)
            sink[static_cast<ptrdiff_t>(i)] = c->ring->buf[static_cast<ptrdiff_t>((head + i) % cap)];
        for (int64_t i = n; i < frames; i++)
            sink[static_cast<ptrdiff_t>(i)] = Cf(0.0f, 0.0f);
        c->ring->head.store(head + n, std::memory_order_release);
        acc += sink[3].real();
    }
    c->cpu_s = thread_cpu_s() - cpu_start;
    if (acc == 1234.5f)
        c->underruns++;
    return nullptr;
}

double hist_percentile_ms(Span<const int32_t> hist, int32_t bins, int64_t total, double q) {   // upper edge of the bin that holds the q-quantile, in ms (0.1 ms bins)
    int64_t acc = 0;
    for (int32_t b = 0; b < bins; b++) {
        acc += hist[b];
        if (total > 0 && static_cast<double>(acc) >= q * static_cast<double>(total))
            return 0.1 * (b + 1);
    }
    return 0.1 * bins;
}

// housekeeping load of cores 0 / 1: a busy loop with memory traffic at a duty per 10 ms (cpp-spike/src/spin.cpp), SCHED_OTHER
void* load_main(void* arg) {
    const NonNull<LoadCtx> c = NonNull<LoadCtx>::from_pointer(static_cast<LoadCtx*>(arg));
    const NonNull<Shared> sh = c->shared.get();
    thread_ready(c->ti, place_self(c->core, 0, true, "load thread"));
    Buffer<float> buf = must(Buffer<float>::create(1 << 18));
    for (ptrdiff_t i = 0; i < buf.size(); i++)
        buf[i] = 0.5f;
    const double per = 0.010;
    double next = mono_s();
    float acc = 0.0f;
    const double cpu_start = thread_cpu_s();
    while (sh->stop.load() == 0) {
        const double busy_end = next + c->duty * per;
        while (mono_s() < busy_end)
            for (int32_t i = 0; i < 2048; i++) {
                buf[i] = buf[i] * 0.999f + 1.0f;
                acc += buf[i];
            }
        next += per;
        if (next > mono_s())
            sleep_until(next);
    }
    c->cpu_s = thread_cpu_s() - cpu_start;
    if (acc == 12345.678f)
        c->cpu_s += 1e-9;
    return nullptr;
}

// ---- the load numbers: CPU clocks of all threads of the test, read by the RX thread at the start and at the end of the measured window, and once per second by a monitor
// thread (RT load per second: the CPU time of the real-time threads of a core in each 1 s wall interval of the window, taken from the CPU clocks of the threads)

constexpr int32_t MAX_THREADS = 24;
constexpr int32_t CORE_BUCKETS = 9;   // index core + 1: unpinned, cores 0 .. 7
constexpr int32_t MAX_SECONDS = 4096;

struct ThreadRef {
    Nullable<ThreadInfo> ti;   // an array of refs is default-constructed, then filled
    const char* name;          // static text
};

struct MonCtx {
    ThreadRef refs[MAX_THREADS];
    int32_t n;
    Nullable<Shared> shared;   // zero state, then assigned
    int32_t core;
    double first;     // monotonic time of the first sample (end of the lead)
    ThreadInfo ti;
    // per interval (second j ends at ends[j]): per core bucket the CPU seconds of all test threads / of the real-time threads in that interval, and the interval length
    Span<double> ends;
    Span<double> len;
    Span<double> cpu_all;   // [MAX_SECONDS][CORE_BUCKETS]
    Span<double> cpu_rt;
    int32_t n_int;
};

double clock_s(clockid_t clk) {
    timespec ts;
    if (clock_gettime(clk, &ts) != 0)
        return 0.0;
    return static_cast<double>(ts.tv_sec) + 1e-9 * static_cast<double>(ts.tv_nsec);
}

int32_t bucket_of(int32_t core) { return core < -1 ? 0 : (core > 7 ? CORE_BUCKETS - 1 : core + 1); }

void* monitor_main(void* arg) {
    const NonNull<MonCtx> m = NonNull<MonCtx>::from_pointer(static_cast<MonCtx*>(arg));
    const NonNull<Shared> sh = m->shared.get();
    // FIFO 80 (the rtprio limit of user klaus on the board) when granted (a sampling error of a few ms on 1 s is below 1 %), SCHED_OTHER otherwise
    const bool placed = place_self(m->core, 80, false, "monitor thread");
    if (!placed && m->core >= 0)
        place_self(m->core, 0, true, "monitor thread");
    thread_ready(m->ti, placed);
    double prev[MAX_THREADS];
    double prev_t = 0.0;
    m->n_int = 0;
    for (int32_t k = 0; sh->stop.load() == 0 && m->n_int < MAX_SECONDS; k++) {
        const double due = m->first + static_cast<double>(k);
        for (double now0 = mono_s(); now0 < due && sh->stop.load() == 0; now0 = mono_s())
            sleep_until(due < now0 + 0.05 ? due : now0 + 0.05);
        if (sh->stop.load() != 0)
            break;
        const double now = mono_s();
        double cur[MAX_THREADS];
        for (int32_t i = 0; i < m->n; i++)
            cur[i] = clock_s(m->refs[i].ti.get()->clk);
        if (k > 0) {
            const int32_t j = m->n_int++;
            m->ends[j] = now;
            m->len[j] = now - prev_t;
            for (int32_t b = 0; b < CORE_BUCKETS; b++)
                m->cpu_all[j * CORE_BUCKETS + b] = m->cpu_rt[j * CORE_BUCKETS + b] = 0.0;
            for (int32_t i = 0; i < m->n; i++) {
                const int32_t b = bucket_of(m->refs[i].ti.get()->core);
                const double d = cur[i] - prev[i];
                m->cpu_all[j * CORE_BUCKETS + b] += d;
                if (m->refs[i].ti.get()->rt_granted)
                    m->cpu_rt[j * CORE_BUCKETS + b] += d;
            }
        }
        for (int32_t i = 0; i < m->n; i++)
            prev[i] = cur[i];
        prev_t = now;
    }
    return nullptr;
}

// ---------------------------------------------------------------- the receiver (the RxStage, DecodeQueue and DecodeWorker of cpp/src/transceiver/)

struct Rx {   // the stage (transceiver/rx_stage.h) and what a1_bench adds: the clock, the expected data
    RxStage stage;
    NonNull<EventQueue> events;         // the stage's events (Producer::RX_STAGE), read by this thread after every block
    NonNull<AckRequestQueue> acks;      // the stage's ACK candidates: drained (a1_bench's own ACK model is request_ack)
    // timing base
    double t0;                  // real: monotonic start of the stream; fast: unused
    bool fast;
    double vnow;                // fast: virtual clock (stream seconds) at the start of the block being processed
    double block_cpu0;          // fast: thread CPU time at the start of that block
    double dev_rate;
    double adapter_ratio;       // core samples per device sample
    // expected data
    NonNull<const Stream> stream;
    NonNull<const Buffer<uint32_t>> crc;
    NonNull<const Options> opt;
    Nullable<Shared> shared;
};

double clock_now(const Rx& rx) { return rx.fast ? rx.vnow + (thread_cpu_s() - rx.block_cpu0) : mono_s() - rx.t0; }

// the injected clocks of the stage (the timing categories: thread CPU time; the stamp of a burst's hand-over to the worker: the monotonic clock), in ns
uint64_t thread_cpu_ns() {
    timespec ts;
    clock_gettime(CLOCK_THREAD_CPUTIME_ID, &ts);
    return static_cast<uint64_t>(ts.tv_sec) * 1000000000ULL + static_cast<uint64_t>(ts.tv_nsec);
}

uint64_t mono_ns() {
    timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return static_cast<uint64_t>(ts.tv_sec) * 1000000000ULL + static_cast<uint64_t>(ts.tv_nsec);
}

// time (stream seconds, from the start of the stream) at which core sample i is in the stream of the thread (its device block is complete)
double avail_of_core(const Rx& rx, int64_t i) {
    const double dev_idx = static_cast<double>(i) / rx.adapter_ratio;
    const double blocks = std::ceil(dev_idx / static_cast<double>(rx.opt->block));
    return blocks * static_cast<double>(rx.opt->block) / rx.dev_rate;
}

// bursts are matched by (kind, seq); user bytes by the CRC of the expected bytes
// st: the statistics of the thread that decoded (RX thread or worker); b / user: the event of the result and its user bytes. Returns true for a correctly decoded data burst.
bool record_result(const Rx& rx, RxStats& st, const BurstReceivedEvent& b, Span<const uint8_t> user, double done_s) {
    const NonNull<const Stream> s = rx.stream;
    const NonNull<const Buffer<uint32_t>> crc = rx.crc;
    int32_t kind = -1;
    bool ok = false;
    if (b.status == DemodStatus::PAYLOAD_DECODED && b.header_ok && b.header.type == TYPE_DATA) {
        kind = 0;
        const int32_t seq = b.header.seq;
        const bool payload_ok = b.n_codewords > 0 && b.cw_ok == static_cast<uint16_t>((1u << b.n_codewords) - 1u);   // every codeword CRC passed
        ok = payload_ok && seq < s->n_ex && b.n_user > 0 && crc32_zlib(user.slice(0, b.n_user)) == crc.ref()[seq];
        if (ok)
            st.ok_data++;
    } else if (b.status == DemodStatus::HEADER_ONLY && b.header_ok && b.header.type == TYPE_ACK) {
        kind = 1;
        ok = b.header.seq < s->n_ex;
        if (ok)
            st.ok_ack++;
    }
    if (!ok)
        st.bad_decode++;
    if (kind >= 0 && b.end > b.start) {
        const double lat = done_s - avail_of_core(rx, b.end.index());
        st.lat_sum[kind] += lat;
        st.lat_n[kind]++;
        if (lat > st.lat_max[kind])
            st.lat_max[kind] = lat;
    }
    return ok && kind == 0;
}

// the RX thread, after every block: the events of the stage. A decoded data burst asks for its ACK build (request_ack); results the stage could not finish
// (a failed header, a payload status without bytes) were not recorded before the move either.
void collect_rx_events(Rx& rx) {
    Event e;
    while (rx.events->pop(Producer::RX_STAGE, e)) {
        if (e.kind != EventKind::BURST_RECEIVED)
            continue;
        const BurstReceivedEvent& b = e.burst;
        if (b.status != DemodStatus::HEADER_ONLY && b.status != DemodStatus::PAYLOAD_DECODED) {
            continue;
        }
        const double done_s = clock_now(rx);
        const Span<const uint8_t> user = b.slot >= 0 ? rx.stage.result_slots().view(b.slot, b.n_user) : Span<const uint8_t>();
        if (record_result(rx, rx.stage.stats(), b, user, done_s) && !rx.shared.is_null())   // true only for a decoded data burst: a header-only result never asks for an ACK
            request_ack(rx.shared.get().ref());
        if (b.slot >= 0)
            rx.stage.result_slots().release(b.slot);
    }
    AckRequest request;
    while (rx.acks->pop(request)) {}
}

// ---- decode worker (task 0077 item 3; task 0096: the DecodeQueue and the DecodeWorker are the library's, this is the thread)

struct WorkerCtx {
    NonNull<const Options> opt;
    NonNull<Shared> shared;
    NonNull<const Rx> rx;
    NonNull<DecodeQueue> queue;
    Nullable<DecodeWorker> worker;      // null unless worker mode
    NonNull<EventQueue> events;         // Producer::DECODE_WORKER, read by this thread right after every service()
    NonNull<AckRequestQueue> acks;      // the worker's ACK candidates: drained
    RxStats st;                         // results of the worker thread (merged into the Rx statistics after the join)
    ThreadInfo ti;
    double cpu_s;
};

void* worker_main(void* arg) {
    const NonNull<WorkerCtx> w = NonNull<WorkerCtx>::from_pointer(static_cast<WorkerCtx*>(arg));
    const NonNull<const Options> opt = w->opt;
    bool placed;
    if (opt->worker_policy == 1)
        placed = place_self(opt->worker_core, opt->worker_fifo, false, "decode worker");
    else
        placed = place_self(opt->worker_core, 0, true, "decode worker", opt->worker_nice);
    thread_ready(w->ti, placed);
    const NonNull<const Rx> rx = w->rx;
    const NonNull<RxStats> st(w->st);
    const NonNull<DecodeWorker> dw = w->worker.get();
    const double cpu_start = thread_cpu_s();
    for (;;) {
        dw->wait_for_work(50);
        const bool closing = w->queue->closed();   // read BEFORE the services: every burst committed before close() is taken by the loop below
        for (;;) {
            if (opt->worker_extra_ms > 0.0 && w->queue->waiting() > 0)   // test hook: the worker is slow, the queue fills and drops
                usleep(static_cast<useconds_t>(opt->worker_extra_ms * 1000.0));
            const double t_start = mono_s();
            const double c0 = thread_cpu_s();
            const DecodeServiceStatus status = dw->service();
            if (status == DecodeServiceStatus::IDLE)
                break;
            const double dt = thread_cpu_s() - c0;
            const double t_end = mono_s();
            const double pushed_at = static_cast<double>(dw->last_pushed_stamp()) * 1e-9;
            st->wait_sum += t_start - pushed_at;
            if (t_start - pushed_at > st->wait_max)
                st->wait_max = t_start - pushed_at;
            st->dec_wall_sum += t_end - t_start;
            if (t_end - t_start > st->dec_wall_max)
                st->dec_wall_max = t_end - t_start;
            st->dec_wall_n++;
            if (status == DecodeServiceStatus::FAILED) {
                fprintf(stderr, "a1_bench: worker demodulate failed\n");
                st->cpu[C_DEMOD_FAIL] += dt;
                st->calls[C_DEMOD_FAIL]++;
                st->other_status++;
                st->bad_decode++;
            }
            Event e;
            while (w->events->pop(Producer::DECODE_WORKER, e)) {
                if (e.kind != EventKind::BURST_RECEIVED)
                    continue;
                const BurstReceivedEvent& b = e.burst;
                const bool decoded = b.status == DemodStatus::PAYLOAD_DECODED;
                const int32_t cat = decoded ? C_DEMOD_DATA : C_DEMOD_FAIL;
                st->cpu[cat] += dt;
                st->calls[cat]++;
                if (dt > st->max_call[cat])
                    st->max_call[cat] = dt;
                if (!decoded)
                    st->other_status++;
                const Span<const uint8_t> user = b.slot >= 0 ? dw->result_slots().view(b.slot, b.n_user) : Span<const uint8_t>();
                if (record_result(rx.ref(), st.ref(), b, user, t_end - rx->t0))
                    request_ack(w->shared.ref());
                if (b.slot >= 0)
                    dw->result_slots().release(b.slot);
            }
            AckRequest request;
            while (w->acks->pop(request)) {}
        }
        if (closing)
            break;
    }
    w->cpu_s = thread_cpu_s() - cpu_start;
    return nullptr;
}

// ---------------------------------------------------------------- one case

struct CaseResult {
    double idle_frac, decode_frac, total_frac, thread_frac;
    double max_lag, p50_lag, p99_lag, p999_lag, max_block_s;
    int64_t blocks, blocks_over_cap, measured_blocks;
    bool all_ok;
};

void print_sched(const char* who, const ThreadInfo& ti) {
    printf("#info %s %s%s%s\n", who, ti.info, ti.placement_ok ? "" : " [REFUSED: not everything asked for was granted]", ti.rt_granted ? " (real-time)" : "");
}

const char* verdict_of(double load) { return load <= 0.70 ? "PASS" : (load <= 0.90 ? "PASS(tight)" : "FAIL"); }

int run_case(const Options& opt, const CaseSpec& cs, const char* name, const TxRateAdapter& rs, const Buffer<Cf>& noise_file) {
    Stream st;
    memset(static_cast<void*>(&st), 0, sizeof st);
    plan_stream(opt, cs, rs, st);
    Buffer<Cf> dev = must(Buffer<Cf>::create(st.n_dev));
    Buffer<Sent> sent = must(Buffer<Sent>::create(st.n_sent > 0 ? st.n_sent : 1));
    Buffer<uint32_t> crc = must(Buffer<uint32_t>::create(st.n_ex > 0 ? st.n_ex : 1));
    if (!fill_stream(opt, cs, rs, noise_file, st, dev, sent, crc))
        return 1;
    const double dev_rate = static_cast<double>(opt.device_rate);
    const int64_t n_blocks = st.n_dev / opt.block;
    const int32_t y_cap = static_cast<int32_t>(st.n_core + 65536);
    const bool worker_mode = opt.worker_core >= 0 && !cs.idle;
    // the queues the stage and the worker are coupled through (the layer's classes; ring capacities: one block's events are read at once, 64 is far above)
    EventQueue event_queue = must(EventQueue::create(EventQueueConfig{16, 64}));
    AckRequestQueue rx_acks = must(AckRequestQueue::create(64));
    AckRequestQueue worker_acks = must(AckRequestQueue::create(64));
    // the decode queue: worker mode only the real size (n_slots x a 3 s burst, pages touched before the case starts); else the smallest one
    DecodeQueue decode_queue = must(DecodeQueue::create(DecodeQueueConfig{worker_mode ? opt.queue_wait : 1, worker_mode ? BURST_BUF_SAMPLES : 4096}));
    RxConfig rc;
    rc.device_rate = opt.device_rate;
    rc.block = opt.block;
    rc.scan_ms = opt.scan_ms;
    rc.gate = opt.gate;
    rc.y_cap = y_cap;
    rc.compact = false;   // the whole stream is kept
    rc.worker_decode = worker_mode;
    rx_config_from_environment(rc);   // MODEM_V3B / MODEM_DC*
    Rx rx = {must(RxStage::create(rc, worker_mode ? Nullable<DecodeQueue>(decode_queue) : Nullable<DecodeQueue>(), NonNull<EventQueue>(event_queue), NonNull<AckRequestQueue>(rx_acks))),
             NonNull<EventQueue>(event_queue), NonNull<AckRequestQueue>(rx_acks), 0.0, false, 0.0, 0.0, dev_rate, 0.0, NonNull<const Stream>(st), NonNull<const Buffer<uint32_t>>(crc),
             NonNull<const Options>(opt), Nullable<Shared>()};
    rx.adapter_ratio = static_cast<double>(rx.stage.adapter().up()) / static_cast<double>(rx.stage.adapter().down());     // core samples per device sample
    rx.fast = opt.fast;
    rx.stage.set_clock(thread_cpu_ns, mono_ns);
    Buffer<int32_t> lag_hist = must(Buffer<int32_t>::create(LAG_BINS + 1));
    for (ptrdiff_t i = 0; i < lag_hist.size(); i++)
        lag_hist[i] = 0;

    // shared state of the threads
    Shared shared;
    shared.stop.store(0);
    lock_init(shared.ack_lock);
    shared.ack_head = shared.ack_tail = 0;
    shared.tx_active = opt.tx_core >= 0 && !cs.idle;
    rx.shared = NonNull<Shared>(shared);
    const int32_t n_slots = opt.queue_wait + 1;
    NullableOwnPtr<DecodeWorker> decode_worker;   // worker mode only (it owns the full Demodulator)
    if (worker_mode)
        decode_worker.set(must(OwnPtr<DecodeWorker>::create_from(must(DecodeWorker::create(DecodeWorkerConfig{opt.device_rate, rc.v3b, rc.dc_fit, RX_RESULT_SLOTS_DEFAULT}, NonNull<DecodeQueue>(decode_queue),
                                                                                            NonNull<EventQueue>(event_queue), NonNull<AckRequestQueue>(worker_acks))))));
    WorkerCtx wk = {NonNull<const Options>(opt), NonNull<Shared>(shared), NonNull<const Rx>(rx), NonNull<DecodeQueue>(decode_queue),
                    worker_mode ? Nullable<DecodeWorker>(decode_worker.get()) : Nullable<DecodeWorker>(), NonNull<EventQueue>(event_queue), NonNull<AckRequestQueue>(worker_acks), {}, {}, 0.0};
    memset(static_cast<void*>(&wk.st), 0, sizeof wk.st);
    thread_info_start(wk.ti, opt.worker_core, "worker");
    Ring ring = {must(Buffer<Cf>::create(1 << 20)), {0}, {0}};
    TxCtx txc = {NonNull<const Options>(opt), cs, NonNull<Shared>(shared), NonNull<Ring>(ring), NonNull<const TxRateAdapter>(rs), static_cast<double>(st.period) / FS, st.lead_s, {}, 0.0, 0, 0, 0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0};
    IoCtx ioc = {NonNull<const Options>(opt), NonNull<Shared>(shared), NonNull<Ring>(ring), {}, 0.0, 0.0, 0, 0, 0, 0, {0}};
    thread_info_start(txc.ti, opt.tx_core, "tx");
    thread_info_start(ioc.ti, opt.tx_core, "io");
    LoadCtx loads[8];
    pthread_t th_worker = 0, th_monitor = 0;
    bool have_tx = false, have_io = false, have_worker = false, have_monitor = false;
    int32_t n_load_started = 0;
    const double start_delay = 0.4;
    shared.t0 = mono_s() + start_delay;
    rx.t0 = shared.t0;
    ThreadInfo rx_ti;
    thread_info_start(rx_ti, opt.rx_core, "rx");
    ThreadRef refs[MAX_THREADS];
    int32_t n_refs = 0;
    if (opt.tx_core >= 0) {
        have_tx = pthread_create(&txc.ti.th, nullptr, tx_main, &txc) == 0;
        have_io = pthread_create(&ioc.ti.th, nullptr, io_main, &ioc) == 0;
        if (have_tx) {
            pthread_getcpuclockid(txc.ti.th, &txc.ti.clk);
            refs[n_refs++] = ThreadRef{NonNull<ThreadInfo>(txc.ti), "tx"};
        }
        if (have_io) {
            pthread_getcpuclockid(ioc.ti.th, &ioc.ti.clk);
            refs[n_refs++] = ThreadRef{NonNull<ThreadInfo>(ioc.ti), "io"};
        }
    }
    if (worker_mode) {
        have_worker = pthread_create(&wk.ti.th, nullptr, worker_main, &wk) == 0;
        th_worker = wk.ti.th;
        if (have_worker) {
            pthread_getcpuclockid(wk.ti.th, &wk.ti.clk);
            refs[n_refs++] = ThreadRef{NonNull<ThreadInfo>(wk.ti), "worker"};
        }
    }
    for (int32_t i = 0; i < opt.n_load; i++) {
        loads[i].core = opt.load_cores[i];
        loads[i].duty = opt.load_duty;
        loads[i].shared = NonNull<Shared>(shared);
        loads[i].cpu_s = 0.0;
        thread_info_start(loads[i].ti, opt.load_cores[i], "load");
        if (pthread_create(&loads[i].ti.th, nullptr, load_main, &loads[i]) == 0) {
            pthread_getcpuclockid(loads[i].ti.th, &loads[i].ti.clk);
            refs[n_refs++] = ThreadRef{NonNull<ThreadInfo>(loads[i].ti), "load"};
            n_load_started++;
        } else {
            loads[i].ti.ready.store(1);
        }
    }
    // the RX thread is this thread
    thread_ready(rx_ti, place_self(opt.rx_core, opt.rx_fifo, false, "rx thread"));
    pthread_getcpuclockid(pthread_self(), &rx_ti.clk);
    refs[n_refs++] = ThreadRef{NonNull<ThreadInfo>(rx_ti), "rx"};
    // wait until the threads are placed (their placement and policy are known), then start the once-per-second monitor
    for (int32_t i = 0; i < n_refs; i++)
        for (int32_t w = 0; w < 2000 && refs[i].ti.get()->ready.load() == 0; w++)
            usleep(1000);
    MonCtx mon;
    memset(static_cast<void*>(&mon), 0, sizeof mon);
    mon.n = n_refs;
    mon.shared = NonNull<Shared>(shared);
    mon.core = opt.monitor_core;
    mon.first = shared.t0 + st.lead_s;
    thread_info_start(mon.ti, opt.monitor_core, "monitor");
    for (int32_t i = 0; i < n_refs; i++)
        mon.refs[i] = refs[i];
    Buffer<double> mon_buf = must(Buffer<double>::create(static_cast<ptrdiff_t>(MAX_SECONDS) * (2 * CORE_BUCKETS + 2)));
    mon.ends = mon_buf.span().slice(0, MAX_SECONDS);
    mon.len = mon_buf.span().slice(MAX_SECONDS, MAX_SECONDS);
    mon.cpu_all = mon_buf.span().slice(2 * MAX_SECONDS, static_cast<ptrdiff_t>(MAX_SECONDS) * CORE_BUCKETS);
    mon.cpu_rt = mon_buf.span().slice(2 * MAX_SECONDS + static_cast<ptrdiff_t>(MAX_SECONDS) * CORE_BUCKETS, static_cast<ptrdiff_t>(MAX_SECONDS) * CORE_BUCKETS);
    if (!opt.fast)
        have_monitor = pthread_create(&th_monitor, nullptr, monitor_main, &mon) == 0;

    const double wall_start = mono_s();
    double cpu_measured_start = 0.0, wall_measured_start = 0.0;
    double cpu_at_start[MAX_THREADS];
    bool measured_started = false;
    CaseResult res;
    memset(&res, 0, sizeof res);
    double lag_sum = 0.0;
    bool ok_run = true;
    for (int64_t k = 0; k < n_blocks && ok_run; k++) {
        const double avail = static_cast<double>((k + 1) * opt.block) / dev_rate;
        if (rx.fast) {
            if (rx.vnow < avail)
                rx.vnow = avail;
            rx.block_cpu0 = thread_cpu_s();
        } else {
            const double target = rx.t0 + avail;
            if (mono_s() < target)
                sleep_until(target);
        }
        const bool measuring = avail >= st.lead_s;
        rx.stage.set_measuring(measuring);
        if (measuring && !measured_started) {
            measured_started = true;
            for (int32_t i = 0; i < n_refs; i++)   // the CPU clocks of all test threads at the end of the lead
                cpu_at_start[i] = clock_s(refs[i].ti.get()->clk);
            cpu_measured_start = thread_cpu_s();
            wall_measured_start = mono_s();
            rx.stage.reset_idle_counters();
        }
        const double c0 = thread_cpu_s();
        auto block_done = rx.stage.process_block(Span<const Cf>(dev.data() + k * opt.block, opt.block), DeviceSample((k + 1) * opt.block));
        if (block_done.is_error()) {
            fprintf(stderr, "a1_bench: block %lld failed: %s\n", static_cast<long long>(k), block_done.error().message().chars());
            ok_run = false;
            break;
        }
        collect_rx_events(rx);
        const double dt = thread_cpu_s() - c0;
        const double now = clock_now(rx);
        if (rx.fast)
            rx.vnow = now;
        const double lag = now - avail;
        lag_sum += lag;
        if (lag > res.max_lag)
            res.max_lag = lag;
        if (dt > res.max_block_s)
            res.max_block_s = dt;
        if (lag > opt.cap)
            res.blocks_over_cap++;
        int32_t bin = static_cast<int32_t>(lag / LAG_BIN_S);
        if (bin < 0)
            bin = 0;
        if (bin > LAG_BINS)
            bin = LAG_BINS;
        lag_hist[bin]++;
        res.blocks++;
    }
    // end of the measured window (end of the tail): the CPU clocks of all threads, once, on one clock
    const double cpu_end = thread_cpu_s();
    const double wall_end = mono_s();
    double cpu_at_end[MAX_THREADS];
    for (int32_t i = 0; i < n_refs; i++)
        cpu_at_end[i] = clock_s(refs[i].ti.get()->clk);
    shared.stop.store(1);
    pthread_mutex_lock(&shared.ack_lock.m);
    pthread_cond_broadcast(&shared.ack_lock.c);
    pthread_mutex_unlock(&shared.ack_lock.m);
    if (have_tx)
        pthread_join(txc.ti.th, nullptr);
    if (have_io)
        pthread_join(ioc.ti.th, nullptr);
    for (int32_t i = 0; i < n_load_started; i++)
        pthread_join(loads[i].ti.th, nullptr);
    if (have_monitor)
        pthread_join(th_monitor, nullptr);
    // the worker finishes what is queued (its CPU after the window is not in the load, its decode times are in the results)
    if (have_worker) {
        decode_queue.close();
        pthread_join(th_worker, nullptr);
        rx.stage.stats().ok_data += wk.st.ok_data;
        rx.stage.stats().ok_ack += wk.st.ok_ack;
        rx.stage.stats().bad_decode += wk.st.bad_decode;
        rx.stage.stats().other_status += wk.st.other_status;
        for (int32_t c = 0; c < C_COUNT; c++) {
            rx.stage.stats().cpu[c] += wk.st.cpu[c];
            rx.stage.stats().calls[c] += wk.st.calls[c];
            if (wk.st.max_call[c] > rx.stage.stats().max_call[c])
                rx.stage.stats().max_call[c] = wk.st.max_call[c];
        }
        for (int32_t k = 0; k < 2; k++) {
            rx.stage.stats().lat_sum[k] += wk.st.lat_sum[k];
            rx.stage.stats().lat_n[k] += wk.st.lat_n[k];
            if (wk.st.lat_max[k] > rx.stage.stats().lat_max[k])
                rx.stage.stats().lat_max[k] = wk.st.lat_max[k];
        }
        rx.stage.stats().dec_wall_sum = wk.st.dec_wall_sum;
        rx.stage.stats().dec_wall_max = wk.st.dec_wall_max;
        rx.stage.stats().dec_wall_n = wk.st.dec_wall_n;
        rx.stage.stats().wait_sum = wk.st.wait_sum;
        rx.stage.stats().wait_max = wk.st.wait_max;
    }

    const double meas_s = static_cast<double>(st.n_core) / FS - st.lead_s;
    const double occ_s = static_cast<double>(st.occupancy_samples) / FS;
    double idle_cpu = 0.0, dec_cpu = 0.0;
    const double dec_noprobe = (rx.stage.stats().cpu[C_DEMOD_DATA] + rx.stage.stats().cpu[C_DEMOD_ACK] + rx.stage.stats().cpu[C_DEMOD_FAIL]) / (occ_s > 0.0 ? occ_s : 1.0);
    for (int32_t c = 0; c < C_COUNT; c++) {
        if (c >= C_PROBE)
            dec_cpu += rx.stage.stats().cpu[c];
        else
            idle_cpu += rx.stage.stats().cpu[c];
    }
    res.idle_frac = idle_cpu / meas_s;
    res.decode_frac = occ_s > 0.0 ? dec_cpu / occ_s : 0.0;
    res.total_frac = res.idle_frac + res.decode_frac;   // the old sum of tasks 0062 .. 0076: two denominators, history only (a1_sum_old)
    const double wall_win = rx.fast ? meas_s : (wall_end - wall_measured_start);
    res.thread_frac = (cpu_end - cpu_measured_start) / wall_win;

    // load per core (task 0077 item 2): CPU time of all test threads on the core in the window / the wall time of the window; the same clock for every thread
    double core_load[CORE_BUCKETS];
    for (int32_t b = 0; b < CORE_BUCKETS; b++)
        core_load[b] = 0.0;
    double thr_load[MAX_THREADS];
    double load_threads_sum = 0.0;   // the housekeeping load threads (cores 0-1) together
    double rx_load = 0.0, worker_load = 0.0, tx_load = 0.0, io_load = 0.0;
    for (int32_t i = 0; i < n_refs; i++) {
        thr_load[i] = measured_started ? (cpu_at_end[i] - cpu_at_start[i]) / wall_win : 0.0;
        core_load[bucket_of(refs[i].ti.get()->core)] += thr_load[i];
        if (strcmp(refs[i].name, "rx") == 0)
            rx_load = thr_load[i];
        else if (strcmp(refs[i].name, "worker") == 0)
            worker_load = thr_load[i];
        else if (strcmp(refs[i].name, "tx") == 0)
            tx_load = thr_load[i];
        else if (strcmp(refs[i].name, "io") == 0)
            io_load = thr_load[i];
        else
            load_threads_sum += thr_load[i];
    }
    // RT load per second: the intervals of the monitor that end inside the window
    double rt_max[CORE_BUCKETS], all_max[CORE_BUCKETS];
    for (int32_t b = 0; b < CORE_BUCKETS; b++)
        rt_max[b] = all_max[b] = 0.0;
    int32_t n_sec = 0;
    for (int32_t j = 0; j < mon.n_int; j++) {
        if (mon.ends[j] > wall_end || mon.len[j] < 0.5)
            continue;
        n_sec++;
        for (int32_t b = 0; b < CORE_BUCKETS; b++) {
            const double r = mon.cpu_rt[j * CORE_BUCKETS + b] / mon.len[j];
            const double a = mon.cpu_all[j * CORE_BUCKETS + b] / mon.len[j];
            if (r > rt_max[b])
                rt_max[b] = r;
            if (a > all_max[b])
                all_max[b] = a;
        }
    }
    const double rt2 = rt_max[bucket_of(2)], rt3 = rt_max[bucket_of(3)];
    const double rt_second_max = rt2 > rt3 ? rt2 : rt3;
    const double l2 = core_load[bucket_of(2)], l3 = core_load[bucket_of(3)];
    const double worst = l2 > l3 ? l2 : l3;
    const char* a1_verdict = verdict_of(worst);

    // percentiles of the lag
    int64_t acc = 0;
    double pc[3] = {0.0, 0.0, 0.0};
    const double lim[3] = {0.5, 0.99, 0.999};
    int32_t li = 0;
    for (ptrdiff_t b = 0; b < lag_hist.size() && li < 3; b++) {
        acc += lag_hist[b];
        while (li < 3 && static_cast<double>(acc) >= lim[li] * static_cast<double>(res.blocks)) {
            pc[li] = static_cast<double>(b + 1) * LAG_BIN_S;
            li++;
        }
    }
    res.p50_lag = pc[0];
    res.p99_lag = pc[1];
    res.p999_lag = pc[2];
    const int64_t n_data_dec = rx.stage.stats().ok_data, n_ack_dec = rx.stage.stats().ok_ack;
    const bool all_ok = ok_run && n_data_dec >= st.n_data_sent && n_ack_dec >= st.n_ack_sent && rx.stage.stats().bad_decode == 0 && rx.stage.n_pending() == 0 && rx.stage.stats().burst_dropped_busy == 0 &&
                        rx.stage.stats().burst_too_big == 0;
    const NonNull<const IdleCounters> ic(rx.stage.idle_counters());
    const double data_ms = rx.stage.stats().calls[C_DEMOD_DATA] > 0 ? 1e3 * rx.stage.stats().cpu[C_DEMOD_DATA] / static_cast<double>(rx.stage.stats().calls[C_DEMOD_DATA]) : 0.0;
    const double ack_ms = rx.stage.stats().calls[C_DEMOD_ACK] > 0 ? 1e3 * rx.stage.stats().cpu[C_DEMOD_ACK] / static_cast<double>(rx.stage.stats().calls[C_DEMOD_ACK]) : 0.0;
    const double probe_ms = rx.stage.stats().calls[C_PROBE] > 0 ? 1e3 * rx.stage.stats().cpu[C_PROBE] / static_cast<double>(rx.stage.stats().calls[C_PROBE]) : 0.0;
    const double air_ms = 1e3 * static_cast<double>(st.burst_len) / FS;
    const double period_ms = 1e3 * static_cast<double>(st.period) / FS;
    const double lat_d = rx.stage.stats().lat_n[0] > 0 ? rx.stage.stats().lat_sum[0] / static_cast<double>(rx.stage.stats().lat_n[0]) : 0.0;
    const double lat_a = rx.stage.stats().lat_n[1] > 0 ? rx.stage.stats().lat_sum[1] / static_cast<double>(rx.stage.stats().lat_n[1]) : 0.0;
    const double dw_mean = rx.stage.stats().dec_wall_n > 0 ? 1e3 * rx.stage.stats().dec_wall_sum / static_cast<double>(rx.stage.stats().dec_wall_n) : 0.0;
    const double qw_mean = rx.stage.stats().dec_wall_n > 0 ? 1e3 * rx.stage.stats().wait_sum / static_cast<double>(rx.stage.stats().dec_wall_n) : 0.0;
    const double late_p9999 = have_io ? hist_percentile_ms(Span<const int32_t>(ioc.hist, 301), 301, ioc.wakes, 0.9999) : 0.0;
    const int64_t n_dec_calls = rx.stage.stats().calls[C_DEMOD_DATA];
    (void)n_dec_calls;

    printf("%-13s %7.1f %7.1f %3d | core3 %.3f core2 %.3f (rx %.3f wk %.3f tx %.3f io %.3f) %s | rt-s c2 %.3f c3 %.3f (cpu-s %.3f %.3f) | idle %.3f%s | lag max %.3f p99 %.3f over %lld | data %lld/%d ack %lld/%d bad %lld drop %lld | io late max %.2f p99.99 %.2f ms | old-sum %.3f%s\n",
           name, air_ms, period_ms, st.n_ex, l3, l2, rx_load, worker_load, tx_load, io_load, a1_verdict, rt2, rt3, all_max[bucket_of(2)], all_max[bucket_of(3)], res.idle_frac, res.idle_frac <= 0.25 ? "" : " (row1 >0.25)",
           res.max_lag, res.p99_lag, static_cast<long long>(res.blocks_over_cap), static_cast<long long>(n_data_dec), st.n_data_sent, static_cast<long long>(n_ack_dec),
           st.n_ack_sent, static_cast<long long>(rx.stage.stats().bad_decode), static_cast<long long>(rx.stage.stats().burst_dropped_busy), 1e3 * ioc.max_late_s, late_p9999, res.total_frac,
           all_ok ? "" : "  ** NOT ALL DECODED **");
    printf("RESULT {\"op\": \"a1\", \"case\": \"%s\", \"mode\": %d, \"bytes\": %d, \"rate\": %d, \"retry\": %d, \"burst_air_ms\": %.2f, \"exchange_ms\": %.2f, \"exchanges\": %d, "
           "\"stream_s\": %.2f, \"pacing\": \"%s\", \"gate\": \"%s\", \"device_rate\": %d, \"block\": %d, \"scan_ms\": %.0f, "
           "\"idle_frac\": %.5f, \"decode_frac\": %.5f, \"decode_frac_no_probe\": %.5f, \"a1_sum_old\": %.5f, \"row1_idle_le_0.25\": %d, \"cap_exceeded\": %d, \"thread_frac\": %.5f, ",
           name, cs.idle ? -1 : cs.mode, cs.idle ? 0 : cs.bytes, cs.idle ? 0 : cs.rate, cs.retry ? 1 : 0, air_ms, period_ms, st.n_ex, static_cast<double>(st.n_core) / FS,
           opt.fast ? "fast_virtual" : "real_time", opt.gate_name, opt.device_rate, opt.block, opt.scan_ms, res.idle_frac, res.decode_frac, dec_noprobe, res.total_frac,
           res.idle_frac <= 0.25 ? 1 : 0, res.blocks_over_cap > 0 ? 1 : 0, res.thread_frac);
    // per core load (the definition of performance-budget.md row A1, task 0077), the threads, RT seconds, verdict
    printf("\"load_def\": \"cpu of the test threads on the core in the window / wall of the window (end of lead to end of tail), one clock\", \"load_wall_s\": %.3f, "
           "\"load_core\": {\"0\": %.5f, \"1\": %.5f, \"2\": %.5f, \"3\": %.5f", wall_win, core_load[bucket_of(0)], core_load[bucket_of(1)], l2, l3);
    if (core_load[bucket_of(-1)] > 0.0)
        printf(", \"unpinned\": %.5f", core_load[bucket_of(-1)]);
    printf("}, \"load_threads\": {\"rx\": %.5f, \"worker\": %.5f, \"tx\": %.5f, \"io\": %.5f, \"housekeeping_load\": %.5f}, "
           "\"rt_second_max\": %.5f, \"rt_second\": {\"core2\": %.5f, \"core3\": %.5f, \"seconds\": %d}, \"cpu_second_max\": {\"core0\": %.5f, \"core1\": %.5f, \"core2\": %.5f, \"core3\": %.5f}, "
           "\"rt_threads\": {\"core2\": \"%s%s%s\", \"core3\": \"%s\"}, \"a1_verdict\": \"%s\", \"a1_verdict_core2\": \"%s\", \"a1_verdict_core3\": \"%s\", \"rt_second_below_0.95\": %d, "
           "\"cpu_s\": {",
           rx_load, worker_load, tx_load, io_load, load_threads_sum, rt_second_max, rt2, rt3, n_sec, all_max[bucket_of(0)], all_max[bucket_of(1)], all_max[bucket_of(2)],
           all_max[bucket_of(3)], txc.ti.rt_granted ? "tx " : "", ioc.ti.rt_granted ? "io " : "", wk.ti.rt_granted && worker_mode ? "worker" : "", rx_ti.rt_granted ? "rx" : "",
           a1_verdict, verdict_of(l2), verdict_of(l3), n_sec > 0 && rt_second_max < 0.95 ? 1 : 0);
    for (int32_t c = 0; c < C_COUNT; c++)
        printf("%s\"%s\": %.5f", c == 0 ? "" : ", ", CAT_NAMES[c], rx.stage.stats().cpu[c]);
    printf("}, \"calls\": {");
    for (int32_t c = 0; c < C_COUNT; c++)
        printf("%s\"%s\": %lld", c == 0 ? "" : ", ", CAT_NAMES[c], static_cast<long long>(rx.stage.stats().calls[c]));
    printf("}, \"decode_ms\": {\"data_mean\": %.3f, \"ack_mean\": %.3f, \"probe_mean\": %.3f, \"data_max\": %.3f, \"ack_max\": %.3f}, "
           "\"lag_s\": {\"max\": %.4f, \"p50\": %.3f, \"p99\": %.3f, \"p999\": %.3f, \"mean\": %.4f, \"cap\": %.2f, \"blocks\": %lld, \"over_cap\": %lld, \"max_block_cpu_s\": %.4f}, "
           "\"decoded\": {\"data_ok\": %lld, \"data_sent\": %d, \"ack_ok\": %lld, \"ack_sent\": %d, \"bad\": %lld, \"unfinished\": %d}, "
           "\"latency_s\": {\"data_mean\": %.4f, \"data_max\": %.4f, \"ack_mean\": %.4f, \"ack_max\": %.4f}, "
           "\"idle_counts\": {\"edges\": %lld, \"skipped_busy\": %lld, \"unranked\": %lld, \"gated\": %lld, \"searched\": %lld, \"candidates\": %lld, \"probes\": %lld, "
           "\"retries\": %lld, \"header_failed\": %lld, \"other\": %lld, \"dropped_pending\": %lld, \"gate_evals\": %lld, \"gate_passes\": %lld}, "
           "\"blanker_events\": %lld, ",
           data_ms, ack_ms, probe_ms, 1e3 * rx.stage.stats().max_call[C_DEMOD_DATA], 1e3 * rx.stage.stats().max_call[C_DEMOD_ACK], res.max_lag, res.p50_lag, res.p99_lag, res.p999_lag,
           res.blocks > 0 ? lag_sum / static_cast<double>(res.blocks) : 0.0, opt.cap, static_cast<long long>(res.blocks), static_cast<long long>(res.blocks_over_cap), res.max_block_s,
           static_cast<long long>(n_data_dec), st.n_data_sent, static_cast<long long>(n_ack_dec), st.n_ack_sent, static_cast<long long>(rx.stage.stats().bad_decode), rx.stage.n_pending(), lat_d,
           rx.stage.stats().lat_max[0], lat_a, rx.stage.stats().lat_max[1], static_cast<long long>(rx.stage.stats().edges), static_cast<long long>(rx.stage.stats().edges_skipped_busy),
           static_cast<long long>(rx.stage.stats().edges_unranked), static_cast<long long>(rx.stage.stats().gated), static_cast<long long>(rx.stage.stats().searched), static_cast<long long>(rx.stage.stats().candidates),
           static_cast<long long>(rx.stage.stats().probes), static_cast<long long>(rx.stage.stats().truncated_retries + rx.stage.stats().no_header_retries), static_cast<long long>(rx.stage.stats().header_failed),
           static_cast<long long>(rx.stage.stats().other_status), static_cast<long long>(rx.stage.stats().dropped_pending), static_cast<long long>(ic->gate_evaluations),
           static_cast<long long>(ic->gate_passes), static_cast<long long>(rx.stage.stats().blanker_events));
    printf("\"tx\": {\"cpu_frac\": %.4f, \"exchanges\": %lld, \"acks\": %lld, \"max_exchange_cpu_ms\": %.2f, \"data_build_cpu_ms\": {\"mean\": %.2f, \"max\": %.2f}, "
           "\"ack_build_cpu_ms\": {\"mean\": %.2f, \"max\": %.2f}, \"ack_after_decode_ms\": {\"mean\": %.2f, \"max\": %.2f}, \"overflow_samples\": %lld}, ",
           tx_load, static_cast<long long>(txc.exchanges), static_cast<long long>(txc.acks), 1e3 * (txc.data_max_s + txc.ack_max_s),
           txc.exchanges > 0 ? 1e3 * txc.data_sum_s / static_cast<double>(txc.exchanges) : 0.0, 1e3 * txc.data_max_s,
           txc.acks > 0 ? 1e3 * txc.ack_sum_s / static_cast<double>(txc.acks) : 0.0, 1e3 * txc.ack_max_s,
           txc.acks > 0 ? 1e3 * txc.ack_delay_sum_s / static_cast<double>(txc.acks) : 0.0, 1e3 * txc.ack_delay_max_s, static_cast<long long>(txc.overflow_samples));
    printf("\"io\": {\"cpu_frac\": %.4f, \"wakes\": %lld, \"max_late_ms\": %.3f, \"late_p9999_ms\": %.1f, \"late_over_1ms\": %lld, \"late_over_5ms\": %lld}, "
           "\"load_cores\": %d, \"load_duty\": %.2f, ",
           io_load, static_cast<long long>(ioc.wakes), 1e3 * ioc.max_late_s, late_p9999, static_cast<long long>(ioc.late_1ms), static_cast<long long>(ioc.late_5ms), n_load_started,
           opt.load_duty);
    printf("\"worker\": {\"mode\": \"%s\", \"core\": %d, \"policy\": \"%s\", \"granted\": %d, \"queue_waiting_capacity\": %d, \"slots\": %d, \"burst_buffer_bytes\": %lld, "
           "\"burst_dropped_busy\": %lld, \"burst_too_big\": %lld, \"queue_max_waiting\": %lld, \"pushed\": %lld, \"probe_decoded_on_rx\": %lld, "
           "\"copy_ms_mean\": %.3f, \"decode_wall_ms\": {\"mean\": %.1f, \"max\": %.1f}, \"decode_cpu_ms\": {\"mean\": %.1f, \"max\": %.1f}, \"queue_wait_ms\": {\"mean\": %.1f, \"max\": %.1f}}, "
           "\"all_ok\": %d}\n",
           worker_mode ? "worker" : "single_thread", worker_mode ? opt.worker_core : -1, worker_mode ? opt.worker_policy_name : "none", worker_mode && wk.ti.placement_ok ? 1 : 0,
           opt.queue_wait, worker_mode ? n_slots : 0, worker_mode ? static_cast<long long>(n_slots) * BURST_BUF_SAMPLES * 8 : 0LL, static_cast<long long>(rx.stage.stats().burst_dropped_busy),
           static_cast<long long>(rx.stage.stats().burst_too_big), static_cast<long long>(rx.stage.stats().queue_max_waiting), static_cast<long long>(worker_mode ? decode_queue.pushed() : 0),
           static_cast<long long>(rx.stage.stats().probe_decoded), rx.stage.stats().calls[C_COPY] > 0 ? 1e3 * rx.stage.stats().cpu[C_COPY] / static_cast<double>(rx.stage.stats().calls[C_COPY]) : 0.0, dw_mean,
           1e3 * rx.stage.stats().dec_wall_max, data_ms, 1e3 * rx.stage.stats().max_call[C_DEMOD_DATA], qw_mean, 1e3 * rx.stage.stats().wait_max, all_ok ? 1 : 0);
    if (have_tx)
        print_sched("tx_thread", txc.ti);
    if (have_io)
        print_sched("io_thread", ioc.ti);
    if (have_worker)
        print_sched("worker_thread", wk.ti);
    if (have_monitor)
        print_sched("monitor_thread", mon.ti);
    print_sched("rx_thread", rx_ti);
    lock_destroy(shared.ack_lock);
    fflush(stdout);
    (void)wall_start;
    return all_ok ? 0 : 1;
}

// ---------------------------------------------------------------- main

bool parse_case(const char* tok, CaseSpec& cs, const BurstBuilder& probe) {
    memset(&cs, 0, sizeof cs);
    if (strcmp(tok, "idle") == 0) {
        cs.idle = true;
        return true;
    }
    char buf[64];
    snprintf(buf, sizeof buf, "%s", tok);
    size_t n = strlen(buf);
    if (n > 0 && buf[n - 1] == 'r') {
        cs.retry = true;
        buf[n - 1] = 0;
    }
    char bytes_s[32];
    int32_t mode, rate;
    if (sscanf(buf, "%d:%31[^:]:%d", &mode, bytes_s, &rate) != 3 || mode < 0 || mode >= N_MODES || rate < 0 || rate > 2)
        return false;
    cs.mode = mode;
    cs.rate = rate;
    if (strcmp(bytes_s, "max") == 0) {
        int32_t b = MAX_USER_BYTES;
        while (b > 1) {
            auto len = probe.burst_length(true, mode, rate, b);
            if (!len.is_error() && static_cast<double>(len.value()) / FS <= MAX_BURST_S)
                break;
            b -= b > 64 ? 16 : 1;
        }
        cs.bytes = b;
    } else {
        cs.bytes = atoi(bytes_s);
    }
    return cs.bytes >= 1 && cs.bytes <= MAX_USER_BYTES;
}

}  // namespace

int main(int argc, char** argv) {
    Options opt;
    for (int i = 1; i < argc; i++) {
        const bool more = i + 1 < argc;
        if (strcmp(argv[i], "--cases") == 0 && more) opt.cases = argv[++i];
        else if (strcmp(argv[i], "--span") == 0 && more) opt.span = atof(argv[++i]);
        else if (strcmp(argv[i], "--lead") == 0 && more) opt.lead = atof(argv[++i]);
        else if (strcmp(argv[i], "--tail") == 0 && more) opt.tail = atof(argv[++i]);
        else if (strcmp(argv[i], "--device-rate") == 0 && more) opt.device_rate = atoi(argv[++i]);
        else if (strcmp(argv[i], "--block") == 0 && more) opt.block = atoi(argv[++i]);
        else if (strcmp(argv[i], "--scan-ms") == 0 && more) opt.scan_ms = atof(argv[++i]);
        else if (strcmp(argv[i], "--gate") == 0 && more) {
            opt.gate_name = argv[++i];
            opt.gate = strcmp(opt.gate_name, "off") == 0 ? IdleGateKind::Off : (strcmp(opt.gate_name, "D") == 0 ? IdleGateKind::D : IdleGateKind::B);
        }
        else if (strcmp(argv[i], "--seed-index") == 0 && more) opt.seed_index = atoi(argv[++i]);
        else if (strcmp(argv[i], "--noise-file") == 0 && more) opt.noise_file = argv[++i];
        else if (strcmp(argv[i], "--cfo") == 0 && more) opt.cfo = atof(argv[++i]);
        else if (strcmp(argv[i], "--cap") == 0 && more) opt.cap = atof(argv[++i]);
        else if (strcmp(argv[i], "--fast") == 0) opt.fast = true;
        else if (strcmp(argv[i], "--rx-core") == 0 && more) opt.rx_core = atoi(argv[++i]);
        else if (strcmp(argv[i], "--rx-fifo") == 0 && more) opt.rx_fifo = atoi(argv[++i]);
        else if (strcmp(argv[i], "--tx-core") == 0 && more) opt.tx_core = atoi(argv[++i]);
        else if (strcmp(argv[i], "--tx-fifo") == 0 && more) opt.tx_fifo = atoi(argv[++i]);
        else if (strcmp(argv[i], "--io-fifo") == 0 && more) opt.io_fifo = atoi(argv[++i]);
        else if (strcmp(argv[i], "--load-duty") == 0 && more) opt.load_duty = atof(argv[++i]);
        else if (strcmp(argv[i], "--worker-core") == 0 && more) {
            opt.worker_core = atoi(argv[++i]);
            opt.worker_explicit = true;
        }
        else if (strcmp(argv[i], "--worker-policy") == 0 && more) {
            opt.worker_policy_name = argv[++i];
            if (strcmp(opt.worker_policy_name, "other") == 0) {
                opt.worker_policy = 0;
                opt.worker_nice = 0;
            } else if (strncmp(opt.worker_policy_name, "nice:", 5) == 0) {
                opt.worker_policy = 0;
                opt.worker_nice = atoi(opt.worker_policy_name + 5);
            } else if (strncmp(opt.worker_policy_name, "fifo:", 5) == 0) {
                opt.worker_policy = 1;
                opt.worker_fifo = atoi(opt.worker_policy_name + 5);
            } else {
                fprintf(stderr, "a1_bench: --worker-policy other | nice:N | fifo:P\n");
                return 2;
            }
        }
        else if (strcmp(argv[i], "--worker-extra-ms") == 0 && more) opt.worker_extra_ms = atof(argv[++i]);
        else if (strcmp(argv[i], "--queue-wait") == 0 && more) opt.queue_wait = atoi(argv[++i]);
        else if (strcmp(argv[i], "--monitor-core") == 0 && more) opt.monitor_core = atoi(argv[++i]);
        else if (strcmp(argv[i], "--load-cores") == 0 && more) {
            char list[64];
            snprintf(list, sizeof list, "%s", argv[++i]);
            for (char* p = strtok(list, ","); p != nullptr && opt.n_load < 8; p = strtok(nullptr, ","))
                opt.load_cores[opt.n_load++] = atoi(p);
        } else {
            fprintf(stderr, "usage: a1_bench [--cases LIST] [--span S] [--lead S] [--tail S] [--device-rate HZ] [--block N] [--scan-ms MS] [--gate off|B|D] [--seed-index K | --noise-file F]\n"
                            "       [--cfo HZ] [--cap S] [--fast] [--rx-core N] [--rx-fifo P] [--tx-core N] [--tx-fifo P] [--io-fifo P] [--load-cores LIST] [--load-duty D]\n"
                            "       [--worker-core N (default 2, -1 = decode on the RX thread)] [--worker-policy other|nice:N|fifo:P] [--queue-wait W (1..6, default 1)] [--monitor-core N]\n"
                            "       [--worker-extra-ms MS (test hook)]\n");
            return 2;
        }
    }
    if (opt.cases == nullptr)
        opt.cases = DEFAULT_CASES;
    if (opt.fast && opt.worker_core >= 0) {
        if (opt.worker_explicit) {
            fprintf(stderr, "a1_bench: --fast (virtual clock) models one thread: use --worker-core -1\n");
            return 2;
        }
        opt.worker_core = -1;
    }
    if (opt.queue_wait < 1 || opt.queue_wait > BURST_QUEUE_MAX_WAITING) {
        fprintf(stderr, "a1_bench: --queue-wait 1 .. %d\n", BURST_QUEUE_MAX_WAITING);
        return 2;
    }
    if (RateAdapter::create(opt.device_rate, 1).is_error() || opt.block < 256 || opt.block > 16384 || opt.span <= 0.0 || opt.lead < 0.5) {
        fprintf(stderr, "a1_bench: device rate 192000 / 150000 / 200000, block 256..16384, span > 0, lead >= 0.5\n");
        return 2;
    }
    int32_t n_noise = 1;
    if (opt.noise_file != nullptr) {
        FILE* f = fopen(opt.noise_file, "rb");
        if (f == nullptr) {
            fprintf(stderr, "a1_bench: cannot open %s\n", opt.noise_file);
            return 2;
        }
        fseek(f, 0, SEEK_END);
        n_noise = static_cast<int32_t>(ftell(f) / 8);
        fclose(f);
        if (n_noise < 226400) {
            fprintf(stderr, "a1_bench: %s: short file (needs >= 1 s at 226.4 kS/s)\n", opt.noise_file);
            return 2;
        }
    }
    Buffer<Cf> noise_file = must(Buffer<Cf>::create(n_noise));
    if (opt.noise_file != nullptr) {
        FILE* f = fopen(opt.noise_file, "rb");
        const size_t got = f != nullptr ? fread(noise_file.data(), 8, static_cast<size_t>(n_noise), f) : 0;
        if (f != nullptr)
            fclose(f);
        if (got != static_cast<size_t>(n_noise)) {
            fprintf(stderr, "a1_bench: short read of %s\n", opt.noise_file);
            return 2;
        }
    }
    RateAdapter probe_adapter = must(RateAdapter::create(opt.device_rate, 1));
    // the generator and the TX proxy go from the core rate to the device rate: ratio down / up of the RX adapter
    const TxRateAdapter rs = must(TxRateAdapter::create(probe_adapter.down(), probe_adapter.up(), 58000.0));
    BurstBuilder probe = must(BurstBuilder::create(MAX_USER_BYTES, KAISER_BETA));
    {
        char info[160];
        describe_self(Span<char>(info, static_cast<ptrdiff_t>(sizeof info)));
        printf("a1_bench: whole receiver (task 0076 item 4), device rate %d, block %d (%.1f ms), scan %.0f ms, gate %s, pacing %s, cap %.2f s, noise %s\n", opt.device_rate, opt.block,
               1e3 * opt.block / opt.device_rate, opt.scan_ms, opt.gate_name, opt.fast ? "FAST (virtual clock queue model)" : "real time", opt.cap,
               opt.noise_file != nullptr ? opt.noise_file : "xorshift (idle_bench)");
        char loads[64] = "none";
        for (int32_t i = 0; i < opt.n_load; i++)
            snprintf(loads + (i == 0 ? 0 : strlen(loads)), sizeof loads - (i == 0 ? 0 : strlen(loads)), "%s%d", i == 0 ? "" : ",", opt.load_cores[i]);
        printf("#info process %s; RX thread asked: core %d fifo %d (-1 / 0: as inherited); TX neighbour: core %d fifo %d, I/O proxy fifo %d (core -1: no TX neighbour); load threads on cores %s at duty %.2f\n",
               info, opt.rx_core, opt.rx_fifo, opt.tx_core, opt.tx_fifo, opt.io_fifo, loads, opt.load_duty);
        printf("#info kernels: fft %s, idle %s, blanker %s, rate adapter %s; rate adapter L / M = %d / %d\n", fft_transform_variant(), idle_kernel_variant(), blanker_block_power_variant(),
               rate_adapter_kernel_variant(), probe_adapter.up(), probe_adapter.down());
        {
            Demodulator full = must(Demodulator::create());
            Demodulator small = must(Demodulator::create(4096));
            const double buf_mb = static_cast<double>(opt.queue_wait + 1) * static_cast<double>(BURST_BUF_SAMPLES) * 8.0 / 1e6;
            printf("#info decode: %s; worker thread asked: core %d policy %s (nice %d / fifo %d); queue: %d waiting + the one in decode = %d slots of %lld samples (%.2f MB each) = %.2f MB; "
                   "demodulator arena %.2f MB, probe instance %.2f MB; monitor core %d\n",
                   opt.worker_core >= 0 ? "decode WORKER thread (header probe on the RX thread, burst copied into a slot and queued)" : "SINGLE THREAD (the RX thread decodes)", opt.worker_core,
                   opt.worker_policy_name, opt.worker_nice, opt.worker_fifo, opt.queue_wait, opt.queue_wait + 1, static_cast<long long>(BURST_BUF_SAMPLES),
                   static_cast<double>(BURST_BUF_SAMPLES) * 8.0 / 1e6, buf_mb, static_cast<double>(full.memory_bytes()) / 1e6, static_cast<double>(small.memory_bytes()) / 1e6,
                   opt.monitor_core);
        }
        printf("load = CPU of the test threads on the core / wall of the window (end of lead to end of tail); rt-s = highest 1 s interval of the real-time threads (limit 0.95); old-sum = idle + decode over two windows (history)\n");
        printf("%-13s %7s %7s %3s | per core and per thread | verdict per core (0.70 / 0.90) | RT second | row 1 | backlog | counts\n", "case", "air ms", "exch ms", "n");
    }
    int rc = 0;
    char list[1024];
    snprintf(list, sizeof list, "%s", opt.cases);
    for (char* tok = strtok(list, ","); tok != nullptr; tok = strtok(nullptr, ",")) {
        CaseSpec cs;
        if (!parse_case(tok, cs, probe)) {
            fprintf(stderr, "a1_bench: bad case %s\n", tok);
            return 2;
        }
        if (!cs.idle) {
            const int32_t len = must(must(BurstBuilder::create(cs.bytes, KAISER_BETA)).burst_length(true, cs.mode, cs.rate, cs.bytes));
            if (static_cast<double>(len) / FS > MAX_BURST_S) {
                printf("%-14s skipped: burst %.2f s is above the 3 s burst limit (ADR 0026)\n", tok, static_cast<double>(len) / FS);
                continue;
            }
        }
        rc |= run_case(opt, cs, tok, rs, noise_file);
    }
    return rc;
}
