// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "blanker_vectors.h"

#include <cmath>
#include <cstdio>
#include <cstring>

#include "base/buffer.h"
#include "rx/blanker.h"
#include "test_framework.h"

using namespace modem;

using namespace test_framework;

namespace modem_test {

namespace {

typedef std::complex<float> Cf;

Buffer<float> load_f32(const char* dir, const char* name) {
    char path[512];
    snprintf(path, sizeof path, "%s/%s", dir, name);
    auto r = read_f32(path);
    if (r.is_error())
        fatal(r.error().message().chars());
    return r.release_value();
}

// largest |a - b| / |b| (b the reference) over n values
double max_relative(const float* a, const float* b, int64_t n) {
    double worst = 0.0;
    for (int64_t i = 0; i < n; i++) {
        const double d = fabs(static_cast<double>(a[i]) - static_cast<double>(b[i]));
        const double scale = fabs(static_cast<double>(b[i]));
        const double rel = scale > 0.0 ? d / scale : (d > 0.0 ? 1.0 : 0.0);
        if (rel > worst)
            worst = rel;
    }
    return worst;
}

struct Run {
    Buffer<Cf> out;
    int32_t n_out;
    Buffer<BlankEvent> events;
    int32_t n_events;
    BlankerStats stats;
    float floor_db;
};

Run run_blanker(Span<const Cf> x, int32_t block, Span<float> pw_trace, Span<float> med_trace) {
    const int32_t n = static_cast<int32_t>(x.size());
    Blanker b = assert_ok("Blanker", Blanker::create(-75000.0));
    b.set_trace(pw_trace, med_trace);
    Run r{assert_ok("Buffer for the blanker output", Buffer<Cf>::create(n + BLANKER_MAX_DELAY)), 0,
          assert_ok("Buffer for the blanker events", Buffer<BlankEvent>::create(1024)), 0, BlankerStats(), 0.0f};
    const int32_t step = block == 0 ? n : block;
    Buffer<Cf> o = assert_ok("Buffer for the output of one call", Buffer<Cf>::create(blanker_output_capacity(step)));
    Buffer<BlankEvent> e = assert_ok("Buffer for the events of one call", Buffer<BlankEvent>::create(blanker_event_capacity(step)));
    for (int32_t pos = 0; pos < n; pos += step) {
        const int32_t len = n - pos < step ? n - pos : step;
        BlankerOutput got = assert_ok("Blanker::advance", b.advance(x.slice(pos, len), o.span(), e.span()));
        memcpy(r.out.data() + r.n_out, o.data(), static_cast<size_t>(got.samples) * sizeof(Cf));
        memcpy(r.events.data() + r.n_events, e.data(), static_cast<size_t>(got.events) * sizeof(BlankEvent));
        r.n_out += got.samples;
        r.n_events += got.events;
    }
    BlankerOutput got = b.finish(o.span(), e.span());
    memcpy(r.out.data() + r.n_out, o.data(), static_cast<size_t>(got.samples) * sizeof(Cf));
    memcpy(r.events.data() + r.n_events, e.data(), static_cast<size_t>(got.events) * sizeof(BlankEvent));
    r.n_out += got.samples;
    r.n_events += got.events;
    r.stats = b.stats();
    r.floor_db = b.floor_db();
    return r;
}

void check_set(const char* dir) {
    char path[512];
    snprintf(path, sizeof path, "%s/input.cf32", dir);
    const Buffer<Cf> x = assert_ok(std::string("read ") + path, read_cf32(path));
    const int32_t n = static_cast<int32_t>(x.size());
    snprintf(path, sizeof path, "%s/expected.json", dir);
    const JsonDocument doc = assert_ok(std::string("parse ") + path, JsonDocument::parse_file(path));
    const JsonValue expected = doc.root();
    const Buffer<float> taps_ref = load_f32(dir, "fir_taps.f32");
    const Buffer<float> pw_ref = load_f32(dir, "block_power.f32");
    const Buffer<float> med_ref = load_f32(dir, "median.f32");
    const int32_t n_blocks = static_cast<int32_t>(expected.get("n_blocks").as_int());
    assert_equals("number of blocks of the input", n_blocks, n / BLANKER_BLOCK);
    assert_equals("block power reference has one value per block", n_blocks, pw_ref.size());
    assert_equals("median reference has one value per block", n_blocks, med_ref.size());

    Buffer<float> taps = assert_ok("Buffer for the FIR taps", Buffer<float>::create(BLANKER_TAPS));
    blanker_fir_taps(taps.span());
    assert_equals("tap reference has BLANKER_TAPS values", BLANKER_TAPS, taps_ref.size());
    const double taps_err = max_relative(taps.data(), taps_ref.data(), BLANKER_TAPS);
    expect_true("FIR taps agree with the reference within 1e-5 relative", taps_err <= 1e-5);

    const JsonValue events = expected.get("events");
    const int32_t n_expected = events.count();
    Buffer<float> pw_trace = assert_ok("Buffer for the block power trace", Buffer<float>::create(n_blocks));
    Buffer<float> med_trace = assert_ok("Buffer for the median trace", Buffer<float>::create(n_blocks));
    const Run whole = run_blanker(x.const_span(), 0, pw_trace.span(), med_trace.span());
    const double pw_err = max_relative(pw_trace.data(), pw_ref.data(), n_blocks);
    const double med_err = max_relative(med_trace.data(), med_ref.data(), n_blocks);
    expect_true("block power agrees with the reference within 1e-5 relative", pw_err <= 1e-5);
    expect_true("median agrees with the reference within 1e-5 relative", med_err <= 1e-5);

    // events exact
    expect_equals("number of blanked events", n_expected, whole.n_events);
    for (int32_t i = 0; i < n_expected && i < whole.n_events; i++) {
        expect_equals("start of event i", events.at(i).at(0).as_int(), whole.events[i].start);
        expect_equals("stop of event i", events.at(i).at(1).as_int(), whole.events[i].stop);
    }
    expect_equals("events dropped by the limiter", expected.get("events_dropped_by_limiter").as_int(), whole.stats.dropped_by_limiter);
    expect_equals("number of blanked samples", expected.get("blank_mask").get("samples").as_int(), whole.stats.blanked_samples);
    assert_equals("output length equals input length", n, whole.n_out);
    // blank mask: output = input outside the events, exactly zero inside
    int32_t e = 0;
    int64_t mask_mismatch = 0;
    for (int32_t i = 0; i < n; i++) {
        while (e < whole.n_events && i >= whole.events[e].stop)
            e++;
        const bool inside = e < whole.n_events && i >= whole.events[e].start;
        const Cf want = inside ? Cf(0.0f, 0.0f) : x[i];
        if (!(whole.out[i] == want))
            mask_mismatch++;
    }
    expect_equals("samples where the output is not the input outside and zero inside the events", 0, mask_mismatch);

    // occupied fraction and floor against the reference (exact percentile of the whole window): the histogram floor is a design
    // approximation (0.5 dB budget), the occupied fraction is reported, not asserted tightly
    const double floor_ref_db = 10.0 * log10(expected.get("floor_p10_of_median").as_number());
    const double occ_ref = expected.get("occupied_fraction").at(1).as_number() * n_blocks;
    expect_true("floor estimate within 0.5 dB of the reference", fabs(static_cast<double>(whole.floor_db) - floor_ref_db) <= 0.5);
    expect_true("occupied blocks within 2 % of the blocks of the reference", fabs(static_cast<double>(whole.stats.occupied) - occ_ref) <= 0.02 * n_blocks);

    // any split gives the identical result
    const int32_t splits[] = {1, 9, 100, 1024, 4097, 33333};
    for (int32_t split : splits) {
        const Run r = run_blanker(x.const_span(), split, Span<float>(), Span<float>());
        bool same = r.n_out == whole.n_out && r.n_events == whole.n_events && memcmp(&r.stats, &whole.stats, sizeof r.stats) == 0 &&
                    memcmp(r.out.data(), whole.out.data(), static_cast<size_t>(whole.n_out) * sizeof(Cf)) == 0;
        for (int32_t i = 0; same && i < whole.n_events; i++)
            same = r.events[i].start == whole.events[i].start && r.events[i].stop == whole.events[i].stop;
        if (!same)
            fprintf(stderr, "    %s: split %d differs from the one-call result\n", dir, split);
        expect_true("split run gives the identical result as the one-call run", same);
    }
    printf("    %s: %d samples, %d blocks, %d events (exact), mask %lld samples; taps %.2e, block power %.2e, median %.2e relative; "
           "floor %.3f dB (reference %.3f), occupied %lld (reference %.0f); ties: %lld decisive, %lld within 1e-6 of a threshold; "
           "splits 1 9 100 1024 4097 33333 identical; kernel %s\n",
           dir, n, n_blocks, whole.n_events, static_cast<long long>(whole.stats.blanked_samples), taps_err, pw_err, med_err,
           static_cast<double>(whole.floor_db), floor_ref_db, static_cast<long long>(whole.stats.occupied), occ_ref,
           static_cast<long long>(whole.stats.ties_decisive), static_cast<long long>(whole.stats.ties_any), blanker_block_power_variant());
}

}  // namespace

void check_blanker(const JsonValue& root, const char* path) {
    const JsonValue sets = root.get("sets");
    expect_true("the vector file has a list of sets", sets.is_valid());
    for (int32_t i = 0; sets.is_valid() && i < sets.count(); i++)
        check_set(sets.at(i).as_string().chars());
    printf("    %s: %d sets\n", path, sets.is_valid() ? sets.count() : 0);
}

}  // namespace modem_test
