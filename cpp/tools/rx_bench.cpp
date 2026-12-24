// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Task 0073 item 5b (FFT) and later items: timing of the receive front end modules. Build here, run on the board by the owner's
// procedure (cross build: cpp/build.py cross --simd neon; idle board, governor performance, temperature and frequency before and
// after, a throttled run is discarded); nothing is transmitted, no hardware is used. Not run on the board yet.
//   rx_bench fft [--sizes 32,64,...,131072] [--reps K] [--inner M] [--ref]   (default: every size of the survey, analysis/results/fft_board_0076/report.md)
//     --ref: time the scalar radix-2 reference kernel (fft_transform_scalar) instead of the production kernel (PFFFT, task 0074)
//     Sizes above 4096 (task 0076 item 2: the ramp search of the pilot tracker) run through FftBank (PFFFT, or the scalar kernel with --ref), the others through Fft.
//     Every size prints its memory line: bytes of the tables / setup / work array of the timed kernel and of the 8 N-byte data array.
//     per size N: median and minimum over K repetitions of the time of ONE forward transform (each repetition times M back-to-back
//     calls and divides by M), in microseconds, and Mflop/s by the budget's convention 5 N log2 N; then the coarse-search batch
//     (481 rows of a 64-value input zero-padded to 128 points, as rx_v1_search.coarse) in ms per batch.
//     Defaults: K = 31, M = 200 (M / 20 for the batch). One "RESULT {...}" JSON line per size.
//   rx_bench decimate|edges|rank|coarse|fine|search_edge|refine|detect|search [--reps K] [--inner M]     (task 0073 item 5c modules, same median rule)
//     decimate     Decimator::decimate of 1 s of input (226 400 samples): ms per second of input (the 81-tap decimator; share of one core = ms / 1000)
//     edges        window_edges on 1 s of decimated noise (56 600 samples): ms per second
//     rank         one rank_hypotheses (two 2048-point FFTs, 9 band weights): us per call
//     coarse       one coarse() map (733 matched-filter outputs, 481 FFTs of 128 points): ms per call
//     fine         one fine() cell (3 x 64 matched-filter outputs, 3 FFTs of 1024 points): us per call
//     search_edge  one full search_edge() on a noise edge (ranking, 2-3 coarse maps, fine cells): ms per call
//     refine       one Refiner::refine (derotation, 2469 + 260 matched-filter outputs of 513 taps): ms per call
//     detect       1 s of noise through decimate + detect (the ungated idle search of the budget, criterion A): ms per second of input and edges per second
//     search       decimate, edges, rank, coarse, fine, search_edge, refine and detect in one run
//   The input is xorshift noise (a fixed seed). Real noise gives about 25 power edges per second; the synthetic stream is reported with its own count.
// The spike's numbers to compare (docs/cpp-port/board-spike-20261108.md A2): PFFFT 1024 / 256 points 58 / 12 us (NEON build), 62.9 / 12.75 us scalar build,
// naive radix-2 108 / 22.5 us.
#include <algorithm>
#include <cmath>
#include <complex>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>

#include "base/buffer.h"
#include "base/func_pointer.h"
#include "base/pointers.h"
#include "dsp/fft.h"
#include "dsp/fft_bank.h"
#include "rx/decimator.h"
#include "rx/refine.h"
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

double median(Buffer<double>& values, int32_t n) {
    std::sort(values.data(), values.data() + n);
    return n % 2 == 1 ? values[n / 2] : 0.5 * (values[n / 2 - 1] + values[n / 2]);
}

// One forward transform with the kernel under test: production (Fft::forward, PFFFT) or the scalar reference kernel.
void forward_with(const Fft& fft, bool reference, Span<const Cf> in, Span<Cf> out) {
    if (reference)
        fft_transform_scalar(fft.tables(), in, out, false);
    else
        fft.forward(in, out);
}

// Zero-padded forward transform (the coarse search): the production path or the same steps with the scalar kernel.
void forward_zero_padded_with(const Fft& fft, bool reference, Span<const Cf> in, Span<Cf> out) {
    if (!reference) {
        fft.forward_zero_padded(in, out);
        return;
    }
    for (ptrdiff_t i = 0; i < out.size(); i++)
        out[i] = i < in.size() ? in[i] : Cf(0.0f, 0.0f);
    fft_transform_scalar(fft.tables(), out, out, false);
}

int run_fft(int argc, char** argv) {
    bool reference = false;
    int32_t reps = 31;
    int32_t inner = 200;
    int32_t sizes[16];
    int32_t n_sizes = 0;
    const int32_t default_sizes[] = {32, 64, 128, 256, 512, 1024, 2048, 4096, 8192, 16384, 32768, 65536, 131072};
    for (int i = 2; i < argc; i++) {
        if (strcmp(argv[i], "--reps") == 0 && i + 1 < argc) {
            reps = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--inner") == 0 && i + 1 < argc) {
            inner = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--ref") == 0) {
            reference = true;
        } else if (strcmp(argv[i], "--sizes") == 0 && i + 1 < argc) {
            char* list = argv[++i];
            for (char* tok = strtok(list, ","); tok != nullptr && n_sizes < 16; tok = strtok(nullptr, ","))
                sizes[n_sizes++] = atoi(tok);
        } else {
            fprintf(stderr, "usage: rx_bench fft [--sizes N,N,...] [--reps K] [--inner M] [--ref]\n");
            return 2;
        }
    }
    if (n_sizes == 0) {
        for (int32_t n : default_sizes)
            sizes[n_sizes++] = n;
    }
    if (reps < 1 || inner < 1) {
        fprintf(stderr, "rx_bench: reps and inner must be >= 1\n");
        return 2;
    }
    const char* kernel_name = reference ? "scalar-radix2" : fft_transform_variant();
    printf("rx_bench fft: kernel %s, %d repetitions x %d calls, median of the per-call time\n", kernel_name, reps, inner);
    printf("%-8s %12s %12s %10s\n", "N", "median us", "minimum us", "Mflop/s");
    Buffer<double> times = must(Buffer<double>::create(reps));
    for (int32_t s = 0; s < n_sizes; s++) {
        const int32_t n = sizes[s];
        const bool banked = n > FFT_MAX_SIZE;
        const int32_t inner_n = n <= 2048 ? inner : std::max(3, static_cast<int32_t>(static_cast<int64_t>(inner) * 2048 / n));   // the big sizes need fewer calls per repetition
        auto fft_or = Fft::create(banked ? 64 : n);   // sizes above 4096 use the bank, the small Fft stays unused
        if (fft_or.is_error()) {
            fprintf(stderr, "rx_bench: %s\n", fft_or.error().message().chars());
            return 1;
        }
        Fft fft = fft_or.release_value();
        auto bank_or = FftBank::create(banked ? n : 0, reference ? 0u : FftBank::ALL_PFFFT);
        if (bank_or.is_error()) {
            fprintf(stderr, "rx_bench: %s\n", bank_or.error().message().chars());
            return 1;
        }
        FftBank bank = bank_or.release_value();
        Buffer<Cf> in = must(Buffer<Cf>::create(n));
        Buffer<Cf> out = must(Buffer<Cf>::create(n));
        for (int32_t i = 0; i < n; i++)
            in[i] = Cf(static_cast<float>((i * 37) % 101) / 101.0f - 0.5f, static_cast<float>((i * 53) % 97) / 97.0f - 0.5f);
        // the bank transforms in place: the input is copied into out before every call (a repeated in-place transform would grow without bound); the time of this copy
        // alone is measured the same way and subtracted
        double copy_time = 0.0;
        if (banked) {
            Buffer<double> copies = must(Buffer<double>::create(reps));
            for (int32_t rep = -1; rep < reps; rep++) {
                const double t0 = now_seconds();
                for (int32_t k = 0; k < inner_n; k++)
                    memcpy(static_cast<void*>(out.data()), static_cast<const void*>(in.data()), static_cast<size_t>(n) * sizeof(Cf));
                const double t1 = now_seconds();
                if (rep >= 0)
                    copies[rep] = (t1 - t0) / inner_n;
            }
            copy_time = median(copies, reps);
        }
        for (int32_t rep = -1; rep < reps; rep++) {   // repetition -1 warms the caches and is not counted
            const double t0 = now_seconds();
            for (int32_t k = 0; k < inner_n; k++) {
                if (banked) {
                    memcpy(static_cast<void*>(out.data()), static_cast<const void*>(in.data()), static_cast<size_t>(n) * sizeof(Cf));
                    bank.forward(n, out.slice(0, n));
                } else {
                    forward_with(fft, reference, in.const_span(), out.span());
                }
            }
            const double t1 = now_seconds();
            if (rep >= 0)
                times[rep] = (t1 - t0) / inner_n - copy_time;
        }
        double minimum = times[0];
        for (int32_t i = 1; i < reps; i++)
            minimum = std::min(minimum, times[i]);
        const double med = median(times, reps);
        const double mflops = 5.0 * n * std::log2(static_cast<double>(n)) / med / 1e6;
        // memory of the timed kernel as a stand-alone instance: scalar = tables 8 N; PFFFT = setup 8 N + work 8 N (an Fft also holds the staging array 8 N and the scalar
        // tables 8 N: Fft::memory_bytes()); the data array is 8 N bytes (a spectrum of N complex floats)
        const ptrdiff_t table_bytes = banked ? (reference ? bank.memory_bytes() : bank.memory_bytes() - bank.work_bytes()) : fft.memory_bytes();
        const ptrdiff_t work_bytes = banked ? bank.work_bytes() : 0;
        const ptrdiff_t kernel_bytes = reference ? 8 * static_cast<ptrdiff_t>(n) : 16 * static_cast<ptrdiff_t>(n);
        printf("%-8d %12.2f %12.2f %10.0f\n", n, 1e6 * med, 1e6 * minimum, mflops);
        printf("    memory N = %d: data array %.1f kB; kernel %s %.1f kB (%s); %s owns %.1f kB (tables / setup %.1f kB, shared work array %.1f kB%s)\n", n,
               8.0 * n / 1024.0, reference ? "scalar" : "PFFFT", static_cast<double>(kernel_bytes) / 1024.0, reference ? "tables 8 N" : "setup 8 N + work 8 N",
               banked ? "FftBank of the sizes 8192 .. N" : "Fft", static_cast<double>(banked ? bank.memory_bytes() : fft.memory_bytes()) / 1024.0,
               static_cast<double>(table_bytes) / 1024.0, static_cast<double>(work_bytes) / 1024.0, banked ? "" : ", staging array included");
        printf("RESULT {\"op\": \"fft\", \"kernel\": \"%s\", \"n\": %d, \"median_us\": %.3f, \"min_us\": %.3f, \"mflops\": %.1f, \"reps\": %d, \"inner\": %d, "
               "\"kernel_bytes\": %td, \"data_bytes\": %td, \"path\": \"%s\"}\n",
               kernel_name, n, 1e6 * med, 1e6 * minimum, mflops, reps, inner_n, kernel_bytes, 8 * static_cast<ptrdiff_t>(n), banked ? "bank" : "fft");
        if (out[0].real() == 1e30f)   // keeps the result observable
            return 1;
    }
    // coarse-search batch: 481 rows of 64 values into 128 points
    {
        const int32_t rows = 481;
        Fft fft = must(Fft::create(128));
        Buffer<Cf> in = must(Buffer<Cf>::create(64));
        Buffer<Cf> out = must(Buffer<Cf>::create(128));
        for (int32_t i = 0; i < 64; i++)
            in[i] = Cf(static_cast<float>(i % 7) - 3.0f, static_cast<float>(i % 5) - 2.0f);
        const int32_t batch_inner = std::max(1, inner / 20);
        float sink = 0.0f;
        for (int32_t rep = -1; rep < reps; rep++) {
            const double t0 = now_seconds();
            for (int32_t k = 0; k < batch_inner; k++)
                for (int32_t r = 0; r < rows; r++) {
                    forward_zero_padded_with(fft, reference, in.const_span(), out.span());
                    sink += std::norm(out[r % 128]);
                }
            const double t1 = now_seconds();
            if (rep >= 0)
                times[rep] = (t1 - t0) / batch_inner;
        }
        const double med = median(times, reps);
        printf("coarse batch %d x (64 -> 128 points): median %.3f ms per batch (%.2f us per row) [%g]\n", rows, 1e3 * med, 1e6 * med / rows, static_cast<double>(sink));
        printf("RESULT {\"op\": \"coarse_batch\", \"kernel\": \"%s\", \"rows\": %d, \"n\": 128, \"median_ms\": %.4f, \"reps\": %d}\n", kernel_name, rows, 1e3 * med, reps);
    }
    return 0;
}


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

struct SearchBench {
    Decimator dec;
    BurstSearch search;
    Refiner refiner;
    Buffer<Cf> y, z, scratch;
    Buffer<float> peaks;
    Buffer<int64_t> edges;
    Buffer<SearchCandidate> cands;
    int64_t edge;
    int32_t n_edges;
    float sink;
};

// median over reps of (time of `inner` calls) / inner; the callable is a FuncPointer with the bench context as reference (no lambdas)
using BenchFn = FuncPointer<void(SearchBench&)>;

double time_per_call(BenchFn fn, SearchBench& ctx, int32_t reps, int32_t inner) {
    Buffer<double> t = must(Buffer<double>::create(reps));
    for (int32_t rep = -1; rep < reps; rep++) {   // repetition -1 warms the caches
        const double t0 = now_seconds();
        for (int32_t k = 0; k < inner; k++)
            fn(ctx);
        const double t1 = now_seconds();
        if (rep >= 0)
            t[rep] = (t1 - t0) / inner;
    }
    return median(t, reps);
}

void b_decimate(SearchBench& c) {
    const NonNull<SearchBench> b(c);
    b->dec.decimate(b->y.const_span().slice(0, 226400), b->z.span().slice(0, 56600));
    b->sink += b->z[7].real();
}
void b_edges(SearchBench& c) {
    const NonNull<SearchBench> b(c);
    auto r = b->search.window_edges(b->z.const_span().slice(0, 56600), 0, b->edges.span());
    b->n_edges = r.has_value() ? r.value().count : -1;
}
void b_rank(SearchBench& c) {
    const NonNull<SearchBench> b(c);
    Ranking rk;
    b->sink += b->search.rank_hypotheses(b->z.const_span().slice(0, 56600), 0, b->edge / 4, rk) ? static_cast<float>(rk.score[0]) : 0.0f;
}
void b_coarse(SearchBench& c) {
    const NonNull<SearchBench> b(c);
    b->search.coarse(b->z.const_span().slice(0, 56600), 0, (b->edge + 256) / 4, 3000, b->peaks.span());
    b->sink += b->peaks[10];
}
void b_fine(SearchBench& c) {
    const NonNull<SearchBench> b(c);
    int64_t idx;
    double cfo, rho;
    b->search.fine(b->z.const_span().slice(0, 56600), 0, (b->edge + 256) / 4, 3000, idx, cfo, rho);
    b->sink += static_cast<float>(rho);
}
void b_search_edge(SearchBench& c) {
    const NonNull<SearchBench> b(c);
    SearchCell cells[SEARCH_MAX_CELLS];
    int32_t n = 0;
    auto r = b->search.search_edge(b->z.const_span().slice(0, 56600), 0, b->edge, Span<SearchCell>(cells, SEARCH_MAX_CELLS), n);
    b->sink += r.has_value() ? static_cast<float>(n) : -1.0f;
}
void b_refine(SearchBench& c) {
    const NonNull<SearchBench> b(c);
    const RefineResult r = b->refiner.refine(b->y.const_span(), 0, 20000, 1234.5);
    b->sink += static_cast<float>(r.cfo_hz);
}
void b_detect(SearchBench& c) {
    const NonNull<SearchBench> b(c);
    b->dec.decimate(b->y.const_span().slice(0, 226400), b->z.span().slice(0, 56600));
    auto r = b->search.detect(b->z.const_span().slice(0, 56600), 0, b->cands.span());
    b->sink += r.has_value() ? static_cast<float>(r.value().count) : -1.0f;
}

int run_search(const char* mode, int argc, char** argv) {
    int32_t reps = 15;
    int32_t inner = 1;
    for (int i = 2; i < argc; i++) {
        if (strcmp(argv[i], "--reps") == 0 && i + 1 < argc)
            reps = atoi(argv[++i]);
        else if (strcmp(argv[i], "--inner") == 0 && i + 1 < argc)
            inner = atoi(argv[++i]);
        else {
            fprintf(stderr, "usage: rx_bench %s [--reps K] [--inner M]\n", mode);
            return 2;
        }
    }
    SearchBench b = {must(Decimator::create()), must(BurstSearch::create(56600)), must(Refiner::create()),
                     noise_stream(226400, 12345u), must(Buffer<Cf>::create(56600)), Buffer<Cf>(),
                     must(Buffer<float>::create(SEARCH_COARSE_POSITIONS)), must(Buffer<int64_t>::create(600)),
                     must(Buffer<SearchCandidate>::create(600)), 0, 0, 0.0f};
    b.dec.decimate(b.y.const_span().slice(0, 226400), b.z.span());
    // an edge on the noise stream: the first one the detector finds, else a fixed position
    {
        auto r = b.search.window_edges(b.z.const_span(), 0, b.edges.span());
        b.edge = r.has_value() && r.value().count > 0 ? b.edges[0] : 40000;
        if (b.edge < 4 * 2048 || b.edge > 4 * 50000)
            b.edge = 4 * 20000;
        printf("noise stream: %d power edges per second (%s), edge used for the per-edge calls: %lld\n", r.has_value() ? r.value().count : -1, "xorshift noise",
               static_cast<long long>(b.edge));
    }
    const bool all = strcmp(mode, "search") == 0;
    const struct { const char* name; BenchFn fn; const char* unit; double scale; } items[] = {
        {"decimate", b_decimate, "ms per second of input", 1e3}, {"edges", b_edges, "ms per second of input", 1e3},
        {"rank", b_rank, "us per call", 1e6}, {"coarse", b_coarse, "ms per call", 1e3}, {"fine", b_fine, "us per call", 1e6},
        {"search_edge", b_search_edge, "ms per call", 1e3}, {"refine", b_refine, "ms per call", 1e3},
        {"detect", b_detect, "ms per second of input (decimate + edges + searches)", 1e3}};
    printf("rx_bench %s: fft kernel %s, median of %d repetitions x %d calls\n", mode, fft_transform_variant(), reps, inner);
    for (const auto it : items) {   // a copy of a small struct (no reference variable, style guide 2.7)
        if (!all && strcmp(mode, it.name) != 0)
            continue;
        const double t = time_per_call(it.fn, b, reps, inner);
        printf("%-12s %12.4f %s\n", it.name, t * it.scale, it.unit);
        printf("RESULT {\"op\": \"%s\", \"median\": %.5f, \"unit\": \"%s\", \"reps\": %d, \"edges_in_stream\": %d, \"fft_kernel\": \"%s\"}\n", it.name, t * it.scale, it.unit, reps,
               b.n_edges, fft_transform_variant());
    }
    if (b.sink == 12345.678f)   // keeps the results observable
        return 1;
    return 0;
}

}  // namespace

int main(int argc, char** argv) {
    if (argc >= 2 && strcmp(argv[1], "fft") == 0)
        return run_fft(argc, argv);
    if (argc >= 2) {
        const char* names[] = {"decimate", "edges", "rank", "coarse", "fine", "search_edge", "refine", "detect", "search"};
        for (const char* n : names)
            if (strcmp(argv[1], n) == 0)
                return run_search(n, argc, argv);
    }
    fprintf(stderr, "usage: rx_bench fft|decimate|edges|rank|coarse|fine|search_edge|refine|detect|search [--reps K] [--inner M]\n");
    return 2;
}
