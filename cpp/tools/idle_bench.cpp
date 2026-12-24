// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Task 0074 item 4e: timing of the whole idle chain per second of input, per module, for the gate off / B / D (modes: idle, kernels, scan; the board runs of the
// report analysis/results/idle_board_0074/ used cpp/tools/run_board_idle.sh). Build here, run on the board by the owner's procedure (cpp/tools/run_board_idle.sh; cross build: cpp/build.py cross --simd neon; idle board, governor performance,
// temperature and frequency before and after, a throttled run is discarded); nothing is transmitted, no hardware is used. Not run on the board yet.
//   idle_bench idle [--reps K] [--noise-file PATH.cf32] [--noise-name NAME] [--seconds S] [--adapter 192000|150000|200000]
//     --adapter HZ (task 0075 item 2c): the RX rate adapter (cpp/src/dsp/rate_adapter.h) over a device-rate stream of n x M / L samples runs in front of the chain in blocks of
//     4096, its output timed and dropped (like the blanker; the later stages read the core-rate input, so the edge counts stay those of the runs without it); row "rate_adapter".
//     Chain (stage numbers of review-package-0073.md): impulse blanker (Blanker over the input in blocks of 4096; its output is timed and dropped, the next stages read the unblanked
//     input so that the edge counts stay comparable) -> fused decimating filter (stage 1', FusedFilter, blocks of 4096) -> power edges (BurstSearch::window_edges)
//     -> per edge: ranking (rank_hypotheses) -> gate (IdleSearch::gate_edge: statistic of the ranked hypotheses and decision) -> full search of the edges that pass
//     (search_ranked) -> merge rule (merge_candidate). Each module is timed separately inside one pass over the input; the pass is repeated K times (default 15,
//     after one warm-up pass) and the MEDIAN of every module and of the pass total is reported. Unit: ms of CPU per second of input; divided by 1000 it is the
//     fraction of ONE core (criterion A1 / idle: 0.25). The same pass is run with the gate off, B (0.20) and D (0.17).
//     Inputs: (1) synthetic xorshift noise, 226 400 samples = 1 s, twice: seed index 183 (12 power edges per second after the fused 125-tap filter, as the 12 of the 0073 chain
//     with its 81-tap decimator; picked with "idle_bench scan --seeds 200": the seeds give 12 .. 31 edges per second, mean 21) and seed index 0 (the seed of rx_bench: 27 edges per second), seed index 195 (31 edges per second, task 0075); (2) with --noise-file a recording at the
//     core rate 226.4 kS/s, complex float32 (tools/make_idle_noise.py makes one from the noise excerpts of tests/data/excerpts: 250 kS/s -> 226.4 kS/s through
//     the receiver's own to_baseband). --seconds S limits the recorded input to its first S seconds (default: all of it).
//     Counts per second of input: power edges, ranked edges, gate passes, full searches, coarse maps (2-3 per search; the "61 coarse searches per second" of
//     idle-load-0054.md section 1 is this count without a gate), candidates. One "RESULT {...}" JSON line per input and gate.
//   idle_bench kernels [--reps K]: the kernels one by one (scalar, NEON where it exists, production) in microseconds per call. idle_bench scan --seeds N: edges per second per seed.
//   Kernels in use: FFT variant (fft_transform_variant) and idle kernel variant (idle_kernel_variant), printed and in every RESULT line.
#include <algorithm>
#include <cmath>
#include <complex>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <utility>

#include "base/buffer.h"
#include "base/func_pointer.h"
#include "dsp/fft.h"
#include "dsp/rate_adapter.h"
#include "dsp/rate_adapter_kernel.h"
#include "rx/blanker.h"
#include "rx/blanker_kernel.h"
#include "rx/fused_filter.h"
#include "rx/idle_kernel.h"
#include "rx/idle_search.h"
#include "rx/power_edges.h"
#include "rx/search.h"
#include "must.h"

using namespace modem;

namespace {

typedef std::complex<float> Cf;

double now_seconds() {
    timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return static_cast<double>(ts.tv_sec) + 1e-9 * static_cast<double>(ts.tv_nsec);
}

double median_of(Span<double> v) {
    const int32_t n = static_cast<int32_t>(v.size());
    std::sort(v.data(), v.data() + n);
    return n % 2 == 1 ? v[n / 2] : 0.5 * (v[n / 2 - 1] + v[n / 2]);
}

// the noise of rx_bench (xorshift32, uniform, seed 12345)
Buffer<Cf> noise_stream(int32_t n, uint32_t seed) {
    Buffer<Cf> x = must(Buffer<Cf>::create(n));
    uint32_t s = seed;
    auto draw = [&s]() {
        s ^= s << 13;
        s ^= s >> 17;
        s ^= s << 5;
        return static_cast<float>(static_cast<int32_t>(s)) / 2147483648.0f;
    };
    for (int32_t i = 0; i < n; i++) {
        const float re = draw();
        const float im = draw();
        x[i] = Cf(re, im);
    }
    return x;
}

Buffer<Cf> read_cf32_file(const char* path) {
    FILE* f = fopen(path, "rb");
    if (f == nullptr) {
        fprintf(stderr, "idle_bench: cannot open %s\n", path);
        return Buffer<Cf>();
    }
    fseek(f, 0, SEEK_END);
    const long bytes = ftell(f);
    fseek(f, 0, SEEK_SET);
    const int32_t n = static_cast<int32_t>(bytes / 8);
    Buffer<Cf> x = must(Buffer<Cf>::create(n));
    if (n > 0 && fread(x.data(), 8, static_cast<size_t>(n), f) != static_cast<size_t>(n)) {
        fprintf(stderr, "idle_bench: short read of %s\n", path);
        fclose(f);
        return Buffer<Cf>();
    }
    fclose(f);
    return x;
}

enum Module { M_BLANKER, M_FILTER, M_EDGES, M_RANK, M_GATE, M_SEARCH, M_MERGE, M_ADAPTER, M_COUNT };
const char* const MODULE_NAMES[M_COUNT] = {"blanker", "fused_filter", "power_edges", "ranking", "gate", "search_on_passing_edges", "merge", "rate_adapter"};

int32_t g_adapter_rate = 0;   // --adapter HZ: device rate of the RX rate adapter put in front of the chain (0: none; the column "rate_adapter" stays 0)

struct PassResult {
    double t[M_COUNT];
    double total;
    int64_t edges, ranked, gate_evals, gate_passes, searches, coarse_maps, candidates;
};

struct Bench {
    FusedFilter filter;
    IdleSearch idle;
    Buffer<Cf> y;           // the input
    Buffer<Cf> z;           // the fused stream
    Buffer<int64_t> edges;
    Buffer<SearchCandidate> cands;
    Blanker blanker;
    Buffer<Cf> bl_out;      // blanker output (timed; the fused filter reads the unblanked input so that the edge counts stay those of the 0073 chain)
    Buffer<BlankEvent> bl_ev;
    ptrdiff_t n_y;
    float sink;
    RateAdapter adapter;    // used only with --adapter (g_adapter_rate != 0); timed and dropped like the blanker
    Buffer<Cf> ad_out;
};

// One pass over the whole input with the gate kind `kind`; every module timed on its own.
bool run_pass(Bench& b, IdleGateKind kind, PassResult& r) {
    memset(&r, 0, sizeof r);
    b.idle.set_gate(kind);
    b.idle.reset_counters();
    const int32_t nz = fused_length(static_cast<int32_t>(b.n_y));
    const double t_start = now_seconds();
    // stage 0a (--adapter): the RX rate adapter over a device-rate stream (the first n x M / L samples of the input: timing only, the next stages read the unchanged
    // core-rate input so that the edge counts stay comparable), blocks of 4096, output timed and dropped
    if (g_adapter_rate != 0) {
        const double a0 = now_seconds();
        const ptrdiff_t n_dev = b.n_y * b.adapter.down() / b.adapter.up();
        for (ptrdiff_t pos = 0; pos < n_dev; pos += 4096) {
            const int32_t len = static_cast<int32_t>(std::min<ptrdiff_t>(4096, n_dev - pos));
            auto got = b.adapter.advance(Span<const Cf>(b.y.data() + pos, len), b.ad_out.span());
            if (got.is_error())
                return false;
            b.sink += b.ad_out[0].real();
        }
        b.adapter.reset();
        r.t[M_ADAPTER] = now_seconds() - a0;
    }
    // stage 0: the impulse blanker over the input in blocks of 4096 (the receiver's call pattern); its own start time (before task 0075's fix the
    // adapter time of stage 0a was counted in the blanker row too)
    const double t_blanker = now_seconds();
    b.blanker.reset();
    for (ptrdiff_t pos = 0; pos < b.n_y; pos += 4096) {
        const int32_t len = static_cast<int32_t>(std::min<ptrdiff_t>(4096, b.n_y - pos));
        auto got = b.blanker.advance(Span<const Cf>(b.y.data() + pos, len), b.bl_out.span(), b.bl_ev.span());
        if (got.is_error())
            return false;
    }
    double t0 = now_seconds();
    r.t[M_BLANKER] = t0 - t_blanker;
    if (b.filter.filter(Span<const Cf>(b.y.data(), b.n_y), b.z.span().slice(0, nz)).is_error())
        return false;
    double t1 = now_seconds();
    r.t[M_FILTER] = t1 - t0;
    const Span<const Cf> z(b.z.data(), nz);
    auto ne = b.idle.search().window_edges(z, 0, b.edges.span());
    const double t2 = now_seconds();
    r.t[M_EDGES] = t2 - t1;
    if (ne.is_error())
        return false;
    r.edges = ne.value().count;
    int32_t n_cand = 0;
    for (int32_t i = 0; i < ne.value().count; i++) {
        const int64_t edge = b.edges[i];
        Ranking rk;
        double a = now_seconds();
        const bool ranked = b.idle.search().rank_hypotheses(z, 0, edge / 4, rk);
        double c = now_seconds();
        r.t[M_RANK] += c - a;
        if (!ranked)
            continue;
        r.ranked++;
        IdleEdgeInfo info;
        a = now_seconds();
        const bool passes = b.idle.gate_edge(z, 0, edge, rk, info);
        c = now_seconds();
        r.t[M_GATE] += c - a;
        if (!passes)
            continue;
        SearchCandidate cand;
        cand.edge = edge;
        a = now_seconds();
        auto found = b.idle.search().search_ranked(z, 0, edge, rk, cand.cell_span(), cand.n_cells);
        c = now_seconds();
        r.t[M_SEARCH] += c - a;
        r.searches++;
        int32_t hyps[3];
        r.coarse_maps += BurstSearch::hypotheses(rk, Span<int32_t>(hyps, 3));
        if (found.is_error())
            return false;
        a = now_seconds();
        if (found.value() && cand.n_cells > 0 && cand.cells[0].rho >= SEARCH_COH_THRESHOLD && n_cand < b.cands.size() - 1)
            n_cand = BurstSearch::merge_candidate(b.cands.span(), n_cand, cand);
        r.t[M_MERGE] += now_seconds() - a;
    }
    r.candidates = n_cand;
    const NonNull<const IdleCounters> cnt(b.idle.counters());
    r.gate_evals = cnt->gate_evaluations;
    r.gate_passes = cnt->gate_passes;
    r.total = now_seconds() - t_start;
    b.sink += b.z[7].real() + static_cast<float>(n_cand);
    return true;
}

int run_input(const char* name, Buffer<Cf>& samples, ptrdiff_t n, int32_t reps) {
    const int32_t nz = fused_length(static_cast<int32_t>(n));
    const double seconds = static_cast<double>(n) / 226400.0;
    Bench b = {must(FusedFilter::create(4096)), must(IdleSearch::create(nz, IdleGateKind::Off)), std::move(samples), must(Buffer<Cf>::create(nz)),
               must(Buffer<int64_t>::create(nz / 100 + 8)), must(Buffer<SearchCandidate>::create(512)),
               must(Blanker::create(BLANKER_CHANNEL_OFFSET_HZ)), must(Buffer<Cf>::create(blanker_output_capacity(4096))),
               must(Buffer<BlankEvent>::create(blanker_event_capacity(4096))), n, 0.0f,
               must(RateAdapter::create(g_adapter_rate != 0 ? g_adapter_rate : 192000, 4096)), must(Buffer<Cf>::create(4096 * 2))};
    const IdleGateKind kinds[3] = {IdleGateKind::Off, IdleGateKind::B, IdleGateKind::D};
    const char* const kind_names[3] = {"off", "B", "D"};
    if (g_adapter_rate != 0)
        printf("RX rate adapter in front of the chain: device rate %d Hz (L / M = %d / %d), kernel %s; its time is the row rate_adapter and part of the total\n", g_adapter_rate, b.adapter.up(), b.adapter.down(),
               rate_adapter_kernel_variant());
    printf("input %s: %.3f s (%td samples at 226.4 kS/s); fft kernel %s, idle kernel %s; median of %d passes (+ 1 warm-up); ms of CPU per second of input (= core fraction x 1000)\n",
           name, seconds, n, fft_transform_variant(), idle_kernel_variant(), reps);
    printf("%-28s %10s %10s %10s\n", "module", "gate off", "gate B", "gate D");
    Buffer<double> samples_t = must(Buffer<double>::create(static_cast<ptrdiff_t>(reps) * (M_COUNT + 1)));
    double med[3][M_COUNT + 1];
    PassResult last[3];
    for (int g = 0; g < 3; g++) {
        PassResult r;
        if (!run_pass(b, kinds[g], r)) {   // warm-up
            fprintf(stderr, "idle_bench: pass failed\n");
            return 1;
        }
        for (int32_t rep = 0; rep < reps; rep++) {
            if (!run_pass(b, kinds[g], r)) {
                fprintf(stderr, "idle_bench: pass failed\n");
                return 1;
            }
            for (int m = 0; m < M_COUNT; m++)
                samples_t[rep * (M_COUNT + 1) + m] = r.t[m];
            samples_t[rep * (M_COUNT + 1) + M_COUNT] = r.total;
            last[g] = r;
        }
        for (int m = 0; m <= M_COUNT; m++) {
            Buffer<double> col = must(Buffer<double>::create(reps));
            for (int32_t rep = 0; rep < reps; rep++)
                col[rep] = samples_t[rep * (M_COUNT + 1) + m];
            med[g][m] = median_of(col.span().slice(0, reps)) * 1e3 / seconds;
        }
    }
    for (int m = 0; m < M_COUNT; m++)
        printf("%-28s %10.3f %10.3f %10.3f\n", MODULE_NAMES[m], med[0][m], med[1][m], med[2][m]);
    printf("%-28s %10.3f %10.3f %10.3f   (median of the pass totals)\n", "total", med[0][M_COUNT], med[1][M_COUNT], med[2][M_COUNT]);
    printf("%-28s %10.4f %10.4f %10.4f   (core fractions of one core; criterion 0.25)\n", "total / 1000", med[0][M_COUNT] / 1e3, med[1][M_COUNT] / 1e3, med[2][M_COUNT] / 1e3);
    printf("per second of input: edges %.1f; ranked %.1f; gate passes %.2f / %.2f (B / D); full searches %.2f / %.2f / %.2f (off / B / D); coarse maps %.2f / %.2f / %.2f; candidates %lld\n",
           static_cast<double>(last[0].edges) / seconds, static_cast<double>(last[0].ranked) / seconds, static_cast<double>(last[1].gate_passes) / seconds,
           static_cast<double>(last[2].gate_passes) / seconds, static_cast<double>(last[0].searches) / seconds, static_cast<double>(last[1].searches) / seconds,
           static_cast<double>(last[2].searches) / seconds, static_cast<double>(last[0].coarse_maps) / seconds, static_cast<double>(last[1].coarse_maps) / seconds,
           static_cast<double>(last[2].coarse_maps) / seconds, static_cast<long long>(last[0].candidates));
    for (int g = 0; g < 3; g++) {
        printf("RESULT {\"op\": \"idle\", \"input\": \"%s\", \"seconds\": %.4f, \"gate\": \"%s\", \"unit\": \"ms per second of input\", \"modules\": {", name, seconds, kind_names[g]);
        for (int m = 0; m < M_COUNT; m++)
            printf("%s\"%s\": %.4f", m == 0 ? "" : ", ", MODULE_NAMES[m], med[g][m]);
        printf("}, \"total_ms\": %.4f, \"core_fraction\": %.5f, \"edges_per_s\": %.2f, \"ranked_per_s\": %.2f, \"gate_passes_per_s\": %.3f, \"searches_per_s\": %.3f, "
               "\"coarse_maps_per_s\": %.3f, \"candidates\": %lld, \"reps\": %d, \"fft_kernel\": \"%s\", \"idle_kernel\": \"%s\"}\n",
               med[g][M_COUNT], med[g][M_COUNT] / 1e3, static_cast<double>(last[g].edges) / seconds, static_cast<double>(last[g].ranked) / seconds,
               static_cast<double>(last[g].gate_passes) / seconds, static_cast<double>(last[g].searches) / seconds, static_cast<double>(last[g].coarse_maps) / seconds,
               static_cast<long long>(last[g].candidates), reps, fft_transform_variant(), idle_kernel_variant());
    }
    if (b.sink == 12345.678f)   // keeps the results observable
        return 1;
    return 0;
}

}  // namespace

// idle_bench kernels [--reps K]: the kernels of idle_kernel.h / blanker_kernel.h one by one at the call sizes of the idle chain, median of K repetitions; microseconds per call
// and the speed-up of the NEON variant (when the build has it) and of the production kernel against the scalar one. Same inputs for all variants.
using FirFn = FuncPointer<void(Span<const float>, Span<const Cf>, int32_t, Span<Cf>)>;
using RowFn = FuncPointer<float(Span<const Cf>, int32_t, Span<const Cf>, Span<Cf>)>;
using MaxFn = FuncPointer<float(Span<const Cf>)>;
using BlFn = FuncPointer<void(Span<const float>, Span<const Cf>, Span<float>)>;

template <typename F>
double time_call_us(int32_t reps, int32_t calls, F&& f) {
    Buffer<double> v = must(Buffer<double>::create(reps));
    for (int32_t r = -1; r < reps; r++) {   // r = -1: warm-up
        const double t0 = now_seconds();
        for (int32_t c = 0; c < calls; c++)
            f(c);
        const double dt = (now_seconds() - t0) / calls * 1e6;
        if (r >= 0)
            v[r] = dt;
    }
    return median_of(v.span().slice(0, reps));
}

int run_kernels(int32_t reps) {
    Buffer<Cf> in = noise_stream(4096 + 600, 777u);
    Buffer<Cf> out = must(Buffer<Cf>::create(4096));
    Buffer<float> taps = must(Buffer<float>::create(256));
    for (int32_t u = 0; u < 256; u++)
        taps[u] = std::cos(0.37f * static_cast<float>(u)) / static_cast<float>(1 + u % 17);
    float sink = 0.0f;
    printf("kernels: idle kernel variant %s, blanker kernel variant %s; median of %d repetitions; us per call (calls per second of input in brackets)\n", idle_kernel_variant(),
           blanker_block_power_variant(), reps);
    printf("%-34s %12s %12s %12s %9s %9s\n", "kernel (call size)", "scalar", "neon", "production", "neon/sc", "prod/sc");
    auto row = [&](const char* name, double sc, double ne, double pr) {
        if (ne > 0.0)
            printf("%-34s %12.3f %12.3f %12.3f %9.3f %9.3f\n", name, sc, ne, pr, ne / sc, pr / sc);
        else
            printf("%-34s %12.3f %12s %12.3f %9s %9.3f\n", name, sc, "-", pr, "-", pr / sc);
        printf("RESULT {\"op\": \"kernel\", \"kernel\": \"%s\", \"scalar_us\": %.4f, \"neon_us\": %.4f, \"production_us\": %.4f}\n", name, sc, ne, pr);
    };
    {   // fused filter: 125 taps, step 4, 1024 outputs (56 600 outputs per second of input)
        auto run = [&](FirFn f) { return time_call_us(reps, 40, [&](int32_t) { f(taps.const_span().slice(0, 125), in.const_span(), 4, out.span().slice(0, 1024)); sink += out[5].real(); }); };
#ifdef MODEM_HAVE_NEON
        const double ne = run(idle_fir_neon);
#else
        const double ne = -1.0;
#endif
        row("idle_fir 125 taps step 4 x 1024 (55/s)", run(idle_fir_scalar), ne, run(idle_fir));
    }
    {   // gate matched filter: 129 taps, step 4, 367 outputs
        auto run = [&](FirFn f) { return time_call_us(reps, 200, [&](int32_t) { f(taps.const_span().slice(0, 129), in.const_span(), 4, out.span().slice(0, 367)); sink += out[5].real(); }); };
#ifdef MODEM_HAVE_NEON
        const double ne = run(idle_fir_neon);
#else
        const double ne = -1.0;
#endif
        row("idle_fir 129 taps step 4 x 367", run(idle_fir_scalar), ne, run(idle_fir));
    }
    {   // gate row: 64 points, stride 2
        auto run = [&](RowFn f) { return time_call_us(reps, 20000, [&](int32_t) { sink += f(in.const_span(), 2, in.const_span().slice(300, 64), out.span().slice(0, 64)); }); };
        row("idle_gate_row 64 points stride 2", run(idle_gate_row_scalar), -1.0, run(idle_gate_row));
    }
    {
        auto run = [&](MaxFn f) { return time_call_us(reps, 20000, [&](int32_t) { sink += f(in.const_span().slice(0, 64)); }); };
        row("idle_max_norm 64", run(idle_max_norm_scalar), -1.0, run(idle_max_norm));
    }
    {   // power edges: window 452 (8 ms at 56.6 kS/s), 56 600 samples (one second of the fused stream)
        Buffer<Cf> z = noise_stream(56600, 31u);
        Buffer<double> sums = must(Buffer<double>::create(56600));
        const double sc = time_call_us(reps, 10, [&](int32_t) { idle_window_sums_scalar(z.const_span(), 452, sums.span()); sink += static_cast<float>(sums[9]); });
        const double pr = time_call_us(reps, 10, [&](int32_t) { idle_window_sums(z.const_span(), 452, sums.span()); sink += static_cast<float>(sums[9]); });
        row("idle_window_sums 56600 w 452 (1/s)", sc, -1.0, pr);
    }
    {   // blanker block power: 112 blocks (1008 outputs); 224.6 calls per second of input
        Buffer<float> bt = must(Buffer<float>::create(BLANKER_TAPS));
        (void)blanker_fir_taps(bt.span());
        Buffer<float> pw = must(Buffer<float>::create(112));
        const int32_t n_u = BLANKER_BLOCK * 112 + BLANKER_TAPS - 1;
        auto run = [&](BlFn f) { return time_call_us(reps, 40, [&](int32_t) { f(bt.const_span(), Span<const Cf>(in.data(), n_u), pw.span()); sink += pw[3]; }); };
#ifdef MODEM_HAVE_NEON
        const double ne = run(blanker_block_power_neon);
#else
        const double ne = -1.0;
#endif
        row("blanker_block_power 112 blocks (225/s)", run(blanker_block_power_scalar), ne, run(blanker_block_power));
    }
    {   // blanker mixing (task 0075 item 2d): 1024 samples per call (221.1 calls per second of input; the wrap of the table splits a few calls)
        Buffer<Cf> mw = noise_stream(1024, 4242u);
        using MixFn = FuncPointer<void(Span<const Cf>, Span<const Cf>, Span<Cf>)>;
        auto run = [&](MixFn f) { return time_call_us(reps, 400, [&](int32_t) { f(Span<const Cf>(in.data(), 1024), mw.const_span(), out.span().slice(0, 1024)); sink += out[9].real(); }); };
#ifdef MODEM_HAVE_NEON
        const double ne = run(blanker_mix_neon);
#else
        const double ne = -1.0;
#endif
        row("blanker_mix 1024 samples (221/s)", run(blanker_mix_scalar), ne, run(blanker_mix));
    }
    return sink == 12345.678f ? 1 : 0;
}

// idle_bench scan [--seeds N]: power edges per second of the fused chain for N seeds of the synthetic noise (to find a seed with about 12 edges per second)
int run_scan(int32_t n_seeds) {
    FusedFilter f = must(FusedFilter::create(4096));
    IdleSearch idle = must(IdleSearch::create(fused_length(226400), IdleGateKind::Off));
    Buffer<Cf> z = must(Buffer<Cf>::create(fused_length(226400)));
    Buffer<int64_t> edges = must(Buffer<int64_t>::create(4096));
    for (int32_t seed = 1; seed <= n_seeds; seed++) {
        Buffer<Cf> y = noise_stream(226400, 12345u + 7919u * static_cast<uint32_t>(seed));
        const int32_t nz = fused_length(226400);
        if (f.filter(Span<const Cf>(y.data(), 226400), z.span().slice(0, nz)).is_error())
            return 1;
        auto ne = idle.search().window_edges(Span<const Cf>(z.data(), nz), 0, edges.span());
        printf("seed %d edges %d\n", seed, ne.is_error() ? -1 : ne.value().count);
    }
    return 0;
}

int main(int argc, char** argv) {
    if (argc >= 2 && strcmp(argv[1], "kernels") == 0)
        return run_kernels(argc >= 4 && strcmp(argv[2], "--reps") == 0 ? atoi(argv[3]) : 21);
    if (argc >= 2 && strcmp(argv[1], "scan") == 0)
        return run_scan(argc >= 4 ? atoi(argv[3]) : 64);
    if (argc < 2 || strcmp(argv[1], "idle") != 0) {
        fprintf(stderr, "usage: idle_bench idle [--reps K] [--noise-file PATH.cf32] [--noise-name NAME] [--seconds S]\n");
        return 2;
    }
    int32_t reps = 15;
    const char* file = nullptr;
    const char* file_name = "recorded_noise";
    double max_seconds = 0.0;
    int32_t seed_index = 0;   // 0: the seed of rx_bench (12345, 27 edges per s through the fused filter); k >= 1: seed 12345 + 7919 k (scan mode)
    for (int i = 2; i < argc; i++) {
        if (strcmp(argv[i], "--reps") == 0 && i + 1 < argc)
            reps = atoi(argv[++i]);
        else if (strcmp(argv[i], "--noise-file") == 0 && i + 1 < argc)
            file = argv[++i];
        else if (strcmp(argv[i], "--noise-name") == 0 && i + 1 < argc)
            file_name = argv[++i];
        else if (strcmp(argv[i], "--seed-index") == 0 && i + 1 < argc)
            seed_index = atoi(argv[++i]);
        else if (strcmp(argv[i], "--seconds") == 0 && i + 1 < argc)
            max_seconds = atof(argv[++i]);
        else if (strcmp(argv[i], "--adapter") == 0 && i + 1 < argc)
            g_adapter_rate = atoi(argv[++i]);
        else {
            fprintf(stderr, "usage: idle_bench idle [--reps K] [--noise-file PATH.cf32] [--noise-name NAME] [--seconds S] [--seed-index K] [--adapter 192000|150000|200000]\n");
            return 2;
        }
    }
    if (reps < 1) {
        fprintf(stderr, "idle_bench: reps must be >= 1\n");
        return 2;
    }
    if (g_adapter_rate != 0 && RateAdapter::create(g_adapter_rate, 1).is_error()) {
        fprintf(stderr, "idle_bench: --adapter takes 192000, 150000 or 200000\n");
        return 2;
    }
    int rc = 0;
    // synthetic noise: seed index 183 gives 12 power edges per second through the fused filter (as the 0073 chain, whose 81-tap decimator gave 12;
    // found by "idle_bench scan": the seeds give 12 .. 31 edges per second, mean 21), seed index 0 is the seed of rx_bench (27 edges per second)
    // task 0075 item 2c: seed index 195 gives 31 edges per second (the top of the 200-seed scan; the only seed above 29)
    const int32_t default_seeds[3] = {183, 0, 195};
    for (int k = 0; k < 3 && rc == 0; k++) {
        const int32_t idx = seed_index != 0 ? seed_index : default_seeds[k];
        if (k > 0 && seed_index != 0)
            break;
        Buffer<Cf> x = noise_stream(226400, 12345u + 7919u * static_cast<uint32_t>(idx));
        rc |= run_input(idx == 183 ? "synthetic_noise_12_edges_per_s"
                                   : (idx == 0 ? "synthetic_noise_27_edges_per_s" : (idx == 195 ? "synthetic_noise_31_edges_per_s" : "synthetic_noise_other_seed")),
                        x, 226400, reps);
    }
    if (file != nullptr) {
        Buffer<Cf> x = read_cf32_file(file);
        ptrdiff_t n = x.size();
        if (max_seconds > 0.0 && static_cast<ptrdiff_t>(max_seconds * 226400.0) < n)
            n = static_cast<ptrdiff_t>(max_seconds * 226400.0);
        if (n < 226400) {
            fprintf(stderr, "idle_bench: the recorded input has %td samples, less than one second at 226.4 kS/s\n", n);
            return 2;
        }
        rc |= run_input(file_name, x, n, reps);
    }
    return rc;
}
