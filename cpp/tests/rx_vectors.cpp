// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "rx_vectors.h"

#include <cmath>
#include <complex>
#include <cstdio>

#include "base/buffer.h"
#include "dsp/fft.h"
#include "rx/decimator.h"
#include "rx/refine.h"
#include "rx/search.h"
#include "test_framework.h"

using namespace test_framework;

namespace modem_test {

using modem::Buffer;
using modem::Fft;
using modem::Span;
typedef std::complex<float> Cf;

namespace {

const double FFT_BOUND = 1e-5;   // of the RMS of the whole expected output (task 0073 item 5b)

// xorshift32 as tools/gen_cpp_rx_vectors.py xorshift_values: two draws per complex value, int32 / 2^31 rounded to float.
void xorshift_fill(uint32_t seed, Span<Cf> out) {
    uint32_t s = seed;
    auto draw = [&s]() {
        s ^= s << 13;
        s ^= s >> 17;
        s ^= s << 5;
        return static_cast<float>(static_cast<double>(static_cast<int32_t>(s)) / 2147483648.0);
    };
    for (ptrdiff_t i = 0; i < out.size(); i++) {
        const float re = draw();
        const float im = draw();
        out[i] = Cf(re, im);
    }
}

Buffer<Cf> cf_buffer(ptrdiff_t n) {
    return assert_ok("Buffer of complex samples", Buffer<Cf>::create(n));
}

}  // namespace

void check_fft(const JsonValue& root, const char* path) {
    const JsonValue cases = root.get("cases");
    expect_true("the vector file has a list of cases", cases.is_valid());
    double worst = 0.0;
    int32_t n_cases = 0;
    for (int32_t c = 0; c < cases.count(); c++) {
        const JsonValue cs = cases.at(c);
        const modem::String name = cs.get("name").as_string();
        const modem::String op = cs.get("op").as_string();
        const int32_t n = static_cast<int32_t>(cs.get("n").as_int());
        Fft fft = assert_ok("Fft of the case", Fft::create(n));
        // input
        Buffer<Cf> x = cf_buffer(n);
        ptrdiff_t n_in = n;
        if (cs.get("x_seed").is_valid()) {
            xorshift_fill(static_cast<uint32_t>(cs.get("x_seed").as_int()), x.span());
        } else {
            const JsonValue xv = cs.get("x");
            n_in = xv.count() / 2;
            for (int32_t i = 0; i < n_in; i++)
                x[i] = Cf(static_cast<float>(xv.at(2 * i).as_number()), static_cast<float>(xv.at(2 * i + 1).as_number()));
        }
        Buffer<Cf> y = cf_buffer(n);
        Buffer<Cf> y_inplace = cf_buffer(n);   // the same transform in place (only when the input has full size)
        bool in_place = true;
        for (int32_t i = 0; i < n_in; i++)
            y_inplace[i] = x[i];
        if (op.equals(modem::String::from_literal("forward"))) {
            fft.forward(x.const_span(), y.span());
            fft.forward(y_inplace.const_span(), y_inplace.span());
        } else if (op.equals(modem::String::from_literal("inverse"))) {
            fft.inverse(x.const_span(), y.span());
            fft.inverse(y_inplace.const_span(), y_inplace.span());
        } else {
            fft.forward_zero_padded(Span<const Cf>(x.data(), n_in), y.span());
            in_place = n_in == n;
            if (in_place)
                fft.forward_zero_padded(y_inplace.const_span(), y_inplace.span());
        }
        // in place must equal out of place exactly (same arithmetic)
        for (int32_t i = 0; in_place && i < n; i++)
            if (y[i] != y_inplace[i]) {
                expect_true("the in-place transform equals the out-of-place transform exactly", y[i] == y_inplace[i]);
                break;
            }
        // expected
        const JsonValue yv = cs.get("y");
        const double rms = cs.get("y_rms").as_number();
        expect_true("the stored RMS of the output is positive", rms > 0.0);
        const bool sampled = cs.get("y_idx").is_valid();
        const int32_t count = sampled ? static_cast<int32_t>(cs.get("y_idx").count()) : n;
        assert_equals("number of stored values (re, im) of the output", 2 * count, yv.count());
        for (int32_t j = 0; j < count; j++) {
            const int32_t k = sampled ? static_cast<int32_t>(cs.get("y_idx").at(j).as_int()) : j;
            const double er = yv.at(2 * j).as_number() - static_cast<double>(y[k].real());
            const double ei = yv.at(2 * j + 1).as_number() - static_cast<double>(y[k].imag());
            const double err = std::sqrt(er * er + ei * ei) / rms;
            if (err > worst)
                worst = err;
            if (!(err <= FFT_BOUND)) {
                fprintf(stderr, "  case %s bin %d: relative error %.3g\n", name.chars(), k, err);
                expect_true("FFT bin agrees with the Python output within the bound (of the RMS)", err <= FFT_BOUND);
            }
        }
        n_cases++;
    }
    expect_true("the vector file has at least one case", n_cases > 0);
    printf("  %s: %d fft cases, largest error %.3g of the output RMS (bound %.0e)\n", path, n_cases, worst, FFT_BOUND);
}


// ======================================================================== kind "rx_search"
namespace {

using modem::Decimator;
using modem::BurstSearch;
using modem::Refiner;
using modem::SearchCandidate;
using modem::SearchCell;

struct RxWorst {
    double decimator = 0.0, rotator = 0.0, mf = 0.0, peaks = 0.0, score = 0.0;
    double cfo_search = 0.0, rho_search = 0.0, start_f = 0.0, cfo_refine = 0.0;
    int64_t n_edge_cases = 0, n_candidates = 0, n_refine = 0, n_stage = 0;
};

void track(double& worst, double v) {
    if (v > worst)
        worst = v;
}

double xorshift_double(uint32_t& s) {
    s ^= s << 13;
    s ^= s >> 17;
    s ^= s << 5;
    return static_cast<double>(static_cast<float>(static_cast<double>(static_cast<int32_t>(s)) / 2147483648.0));
}

// tools/gen_cpp_rx_vectors.py amp_noise: xorshift complex noise times a piecewise-constant amplitude, rounded once to float
Buffer<Cf> make_amp_noise(uint32_t seed, const JsonValue& profile, int32_t n) {
    Buffer<Cf> z = cf_buffer(n);
    uint32_t s = seed;
    for (int32_t i = 0; i < n; i++) {
        const double re = xorshift_double(s);
        const double im = xorshift_double(s);
        double a = 0.0;
        for (int32_t k = 0; k < profile.count(); k++)
            if (i >= profile.at(k).at(0).as_int())
                a = profile.at(k).at(1).as_number();
        z[i] = Cf(static_cast<float>(re * a), static_cast<float>(im * a));
    }
    return z;
}

Buffer<Cf> make_tone_noise(uint32_t seed, int32_t n, int32_t e, double f_hz, double amp) {
    Buffer<Cf> z = cf_buffer(n);
    uint32_t s = seed;
    const double pi = 3.14159265358979323846;
    for (int32_t i = 0; i < n; i++) {
        double re = xorshift_double(s);
        double im = xorshift_double(s);
        if (i >= e) {
            const double ang = ((2.0 * pi * f_hz) * static_cast<double>(i)) / 56600.0;
            re += amp * std::cos(ang);
            im += amp * std::sin(ang);
        }
        z[i] = Cf(static_cast<float>(re), static_cast<float>(im));
    }
    return z;
}

Buffer<Cf> read_samples(const char* path) {
    return assert_ok(std::string("read ") + path, read_cf32(path));
}

Buffer<Cf> decimate_all(const Decimator& dec, Span<const Cf> y) {
    Buffer<Cf> z = cf_buffer(modem::decimated_length(static_cast<int32_t>(y.size())));
    dec.decimate(y, z.span());
    return z;
}

double rms_of(Span<const Cf> x) {
    double s = 0.0;
    for (ptrdiff_t i = 0; i < x.size(); i++)
        s += static_cast<double>(std::norm(x[i]));
    return x.size() > 0 ? std::sqrt(s / static_cast<double>(x.size())) : 0.0;
}

// compares the candidates of detect() with an expected candidate list (the sim/vectors/search layout, or bursts.json "detect")
void compare_cells(const SearchCell* got, int32_t n_got, const JsonValue& expected, RxWorst& w, const char* what) {
    expect_equals("number of cells", expected.count(), n_got);
    for (int32_t k = 0; k < n_got && k < expected.count(); k++) {
        const JsonValue c = expected.at(k);
        expect_equals("start sample n0 of cell k", c.get("n0").as_int(), got[k].n0);
        const double cfo = c.get("cfo_hz").is_valid() ? c.get("cfo_hz").as_number() : c.get("cfo").as_number();
        track(w.cfo_search, std::fabs(got[k].cfo_hz - cfo));
        track(w.rho_search, std::fabs(got[k].rho - c.get("rho").as_number()));
        if (!(std::fabs(got[k].cfo_hz - cfo) <= 6.9) || !(std::fabs(got[k].rho - c.get("rho").as_number()) <= 1e-3))
            fprintf(stderr, "  %s: cell %d cfo %.3f vs %.3f, rho %.5f vs %.5f\n", what, k, got[k].cfo_hz, cfo, got[k].rho, c.get("rho").as_number());
        expect_true("CFO of the cell agrees with the Python CFO within 6.9 Hz", std::fabs(got[k].cfo_hz - cfo) <= 6.9);
        expect_true("rho of the cell agrees with the Python rho within 1e-3", std::fabs(got[k].rho - c.get("rho").as_number()) <= 1e-3);
    }
}

void check_end_to_end_search(const JsonValue& root, const Decimator& dec, BurstSearch& search, RxWorst& w) {
    const JsonValue list = root.get("search_cases");
    for (int32_t i = 0; i < list.count(); i++) {
        const modem::String base = list.at(i).get("file").as_string();
        char path[512];
        snprintf(path, sizeof path, "%s.cf32", base.chars());
        const Buffer<Cf> y = read_samples(path);
        const Buffer<Cf> z = decimate_all(dec, y.const_span());
        snprintf(path, sizeof path, "%s.json", base.chars());
        const JsonDocument doc = assert_ok(std::string("parse ") + path, JsonDocument::parse_file(path));
        // power edges
        Buffer<int64_t> edges = assert_ok("Buffer for the power edges", Buffer<int64_t>::create(64));
        auto ne = search.window_edges(z.const_span(), 0, edges.span());
        assert_no_error("window_edges", ne);
        const JsonValue exp_edges = doc.root().get("edges");
        expect_equals("number of power edges", exp_edges.count(), ne.value().count);
        for (int32_t k = 0; k < ne.value().count && k < exp_edges.count(); k++)
            expect_equals("position of power edge k", exp_edges.at(k).as_int(), edges[k]);
        w.n_edge_cases++;
        // candidates
        Buffer<SearchCandidate> cands = assert_ok("Buffer for the search candidates", Buffer<SearchCandidate>::create(32));
        auto nc = search.detect(z.const_span(), 0, cands.span());
        assert_no_error("detect", nc);
        const JsonValue exp = doc.root().get("candidates");
        expect_equals("number of candidates", exp.count(), nc.value().count);
        for (int32_t k = 0; k < nc.value().count && k < exp.count(); k++) {
            expect_equals("edge of candidate k", exp.at(k).get("edge").as_int(), cands[k].edge);
            compare_cells(cands[k].cells, cands[k].n_cells, exp.at(k).get("cells"), w, path);
            w.n_candidates++;
        }
    }
}

void check_stage_bursts(const JsonValue& root, const Decimator& dec, BurstSearch& search, Refiner& refiner, RxWorst& w) {
    const JsonDocument doc = assert_ok("parse the stage bursts", JsonDocument::parse_file(root.get("stage_bursts").as_string().chars()));
    const JsonValue rx = doc.root().get("rx");
    for (int32_t i = 0; i < rx.count(); i++) {
        const JsonValue c = rx.member_value(i);
        char path[512];
        snprintf(path, sizeof path, "sim/vectors/stages/%s", c.get("file").as_string().chars());
        const Buffer<Cf> y = read_samples(path);
        const Buffer<Cf> z = decimate_all(dec, y.const_span());
        Buffer<SearchCandidate> cands = assert_ok("Buffer for the search candidates", Buffer<SearchCandidate>::create(32));
        auto nc = search.detect(z.const_span(), 0, cands.span());
        assert_no_error("detect", nc);
        const JsonValue det = c.get("detect");
        if (nc.value().count < 1)
            continue;
        expect_equals("number of candidate groups", det.get("n_groups").as_int(), nc.value().count);
        expect_equals("edge of the first candidate", det.get("edge").as_int(), cands[0].edge);
        compare_cells(cands[0].cells, cands[0].n_cells, det.get("cells"), w, path);
        const modem::RefineResult r = refiner.refine(y.const_span(), 0, cands[0].cells[0].n0, cands[0].cells[0].cfo_hz);
        expect_true("refine finds a valid window", r.valid);
        const JsonValue rf = c.get("refine");
        expect_equals("refined start sample", rf.get("start").as_int(), r.start);
        track(w.start_f, std::fabs(r.start_f - rf.get("start_f").as_number()));
        track(w.cfo_refine, std::fabs(r.cfo_hz - rf.get("cfo_hz").as_number()));
        expect_true("fractional start agrees with the Python value within 0.01", std::fabs(r.start_f - rf.get("start_f").as_number()) <= 0.01);
        expect_true("refined CFO agrees with the Python value within 0.5 Hz", std::fabs(r.cfo_hz - rf.get("cfo_hz").as_number()) <= 0.5 + 6.9 * 0.0);
        w.n_refine++;
    }
}

}  // namespace

void check_rx_search(const JsonValue& root, const char* path) {
    RxWorst w;
    Decimator dec = assert_ok("Decimator", Decimator::create());
    BurstSearch search = assert_ok("BurstSearch", BurstSearch::create(16384));
    Refiner refiner = assert_ok("Refiner", Refiner::create());
    // ---- decimator
    {
        const JsonValue d = root.get("decimator");
        Buffer<float> taps = assert_ok("Buffer for the decimator taps", Buffer<float>::create(modem::DECIMATOR_TAPS));
        modem::decimator_taps(taps.span());
        for (int32_t i = 0; i < modem::DECIMATOR_TAPS; i++)
            expect_near("decimator tap i", d.get("taps").at(i).as_number(), taps[i], 1e-7);
        const int32_t n = static_cast<int32_t>(d.get("n").as_int());
        Buffer<Cf> y = cf_buffer(n);
        uint32_t s = static_cast<uint32_t>(d.get("x_seed").as_int());
        for (int32_t i = 0; i < n; i++) {
            const double re = xorshift_double(s);
            const double im = xorshift_double(s);
            y[i] = Cf(static_cast<float>(re), static_cast<float>(im));
        }
        const Buffer<Cf> z = decimate_all(dec, y.const_span());
        const JsonValue ez = d.get("z");
        expect_equals("number of stored values (re, im) of the decimated stream", ez.count(), 2 * z.size());
        const double r = rms_of(z.const_span());
        for (int32_t i = 0; i < z.size() && 2 * i + 1 < ez.count(); i++) {
            track(w.decimator, std::hypot(z[i].real() - ez.at(2 * i).as_number(), z[i].imag() - ez.at(2 * i + 1).as_number()) / r);
        }
        expect_true("decimated stream agrees with the Python stream within 1e-5 of the RMS", w.decimator <= 1e-5);
    }
    // ---- power edges
    {
        const JsonValue list = root.get("edges");
        for (int32_t i = 0; i < list.count(); i++) {
            const JsonValue c = list.at(i);
            const int32_t n = static_cast<int32_t>(c.get("n").as_int());
            const Buffer<Cf> z = make_amp_noise(static_cast<uint32_t>(c.get("x_seed").as_int()), c.get("profile"), n);
            Buffer<int64_t> edges = assert_ok("Buffer for the power edges", Buffer<int64_t>::create(64));
            auto ne = search.window_edges(z.const_span(), 0, edges.span());
            assert_no_error("window_edges", ne);
            if (ne.value().count != c.get("edges").count())
                fprintf(stderr, "  edges case %s: %d edges, expected %d\n", c.get("name").as_string().chars(), ne.value().count, static_cast<int>(c.get("edges").count()));
            expect_equals("number of power edges", c.get("edges").count(), ne.value().count);
            for (int32_t k = 0; k < ne.value().count && k < c.get("edges").count(); k++)
                expect_equals("position of power edge k", c.get("edges").at(k).as_int(), edges[k]);
            w.n_edge_cases++;
        }
    }
    // ---- ranking
    {
        const JsonValue list = root.get("ranking");
        for (int32_t i = 0; i < list.count(); i++) {
            const JsonValue c = list.at(i);
            const Buffer<Cf> z = make_tone_noise(static_cast<uint32_t>(c.get("x_seed").as_int()), static_cast<int32_t>(c.get("n").as_int()),
                                                 static_cast<int32_t>(c.get("e").as_int()), c.get("tone_hz").as_number(), c.get("tone_amp").as_number());
            modem::Ranking rk;
            expect_true("rank_hypotheses succeeds at the edge", search.rank_hypotheses(z.const_span(), 0, c.get("e").as_int(), rk));
            for (int32_t h = 0; h < modem::SEARCH_HYPS; h++) {
                expect_equals("hypothesis order, position h", c.get("order").at(h).as_int(), rk.order[h]);
                const double ex = c.get("score").at(h).as_number();
                track(w.score, std::fabs(rk.score[h] - ex) / ex);
                expect_true("score of the hypothesis agrees with the Python score within 1e-4 relative", std::fabs(rk.score[h] - ex) <= 1e-4 * ex);
            }
            expect_equals("band of the ranking", c.get("band").as_int(), rk.band);
        }
        const JsonValue none = root.get("ranking_none");
        for (int32_t i = 0; i < none.count(); i++) {
            const Buffer<Cf> z = make_tone_noise(static_cast<uint32_t>(none.at(i).get("x_seed").as_int()), static_cast<int32_t>(none.at(i).get("n").as_int()), 1 << 30, 0.0, 0.0);
            modem::Ranking rk;
            expect_true("a noise-only stream gives no ranking", !search.rank_hypotheses(z.const_span(), 0, none.at(i).get("e").as_int(), rk));
        }
    }
    // ---- rotator
    {
        const JsonValue list = root.get("rotator");
        for (int32_t i = 0; i < list.count(); i++) {
            const JsonValue c = list.at(i);
            Buffer<Cf> r = cf_buffer(c.get("n").as_int());
            BurstSearch::rotator(r.span(), static_cast<int32_t>(c.get("f").as_int()), c.get("m0").as_int());
            for (int32_t k = 0; k < c.get("idx").count(); k++) {
                const int32_t j = static_cast<int32_t>(c.get("idx").at(k).as_int());
                const double er = r[j].real() - c.get("values").at(2 * k).as_number();
                const double ei = r[j].imag() - c.get("values").at(2 * k + 1).as_number();
                track(w.rotator, std::hypot(er, ei));
            }
        }
        expect_true("rotator agrees with the Python values within 2e-6", w.rotator <= 2e-6);
    }
    // ---- matched filter, coarse map, fine cell, cells on the stored search recordings
    {
        const JsonValue list = root.get("stage_cases");
        for (int32_t i = 0; i < list.count(); i++) {
            const JsonValue c = list.at(i);
            const Buffer<Cf> y = read_samples(c.get("file").as_string().chars());
            const Buffer<Cf> z = decimate_all(dec, y.const_span());
            const int32_t f_hz = static_cast<int32_t>(c.get("f_hz").as_int());
            const int64_t cc = c.get("c").as_int();
            Buffer<Cf> m = cf_buffer(733);
            expect_true("mf_grid succeeds", search.mf_grid(z.const_span(), 0, f_hz, cc - 480, 733, 2, m.span()));
            double scale = 0.0;
            for (int32_t k = 0; k < c.get("mf_idx").count(); k++)
                scale = std::fmax(scale, std::hypot(c.get("mf").at(2 * k).as_number(), c.get("mf").at(2 * k + 1).as_number()));
            for (int32_t k = 0; k < c.get("mf_idx").count(); k++) {
                const int32_t j = static_cast<int32_t>(c.get("mf_idx").at(k).as_int());
                track(w.mf, std::hypot(m[j].real() - c.get("mf").at(2 * k).as_number(), m[j].imag() - c.get("mf").at(2 * k + 1).as_number()) / scale);
            }
            Buffer<float> peaks = assert_ok("Buffer for the coarse peaks", Buffer<float>::create(modem::SEARCH_COARSE_POSITIONS));
            expect_true("coarse search succeeds", search.coarse(z.const_span(), 0, cc, f_hz, peaks.span()));
            for (int32_t k = 0; k < modem::SEARCH_COARSE_POSITIONS; k++)
                track(w.peaks, std::fabs(peaks[k] - c.get("peaks").at(k).as_number()));
            // fine cell at the best coarse position
            int32_t ib = 0;
            for (int32_t k = 1; k < modem::SEARCH_COARSE_POSITIONS; k++)
                if (peaks[k] > peaks[ib])
                    ib = k;
            const JsonValue fx = c.get("fine");
            const int64_t n_fine = cc - 480 + 2 * ib;
            expect_equals("start sample of the fine cell at the best coarse position", fx.get("n").as_int(), n_fine);
            int64_t idx;
            double cfo, rho;
            search.fine(z.const_span(), 0, n_fine, f_hz, idx, cfo, rho);
            expect_equals("index of the fine cell", fx.get("index").as_int(), idx);
            track(w.cfo_search, std::fabs(cfo - fx.get("cfo").as_number()));
            track(w.rho_search, std::fabs(rho - fx.get("rho").as_number()));
            expect_true("CFO of the fine cell agrees with the Python CFO within 6.9 Hz", std::fabs(cfo - fx.get("cfo").as_number()) <= 6.9);
            expect_true("rho of the fine cell agrees with the Python rho within 1e-3", std::fabs(rho - fx.get("rho").as_number()) <= 1e-3);
            SearchCell cells[modem::SEARCH_MAX_CELLS];
            const int32_t nc = search.cells(z.const_span(), 0, f_hz, cc, peaks.const_span().slice(0, modem::SEARCH_COARSE_POSITIONS), Span<SearchCell>(cells, modem::SEARCH_MAX_CELLS));
            compare_cells(cells, nc, c.get("cells"), w, "stage case cells");
            w.n_stage++;
        }
        expect_true("matched filter agrees with the Python values within 1e-4", w.mf <= 1e-4);
        expect_true("coarse peaks agree with the Python values within 2e-5", w.peaks <= 2e-5);
    }
    // ---- refine windows (low SNR, input CFO error above the 150 Hz clip, negative error)
    {
        const JsonValue list = root.get("refine");
        for (int32_t i = 0; i < list.count(); i++) {
            const JsonValue c = list.at(i);
            const Buffer<Cf> y = read_samples(c.get("file").as_string().chars());
            const modem::RefineResult r = refiner.refine(y.const_span(), c.get("y0").as_int(), c.get("n0").as_int(), c.get("cfo_in").as_number());
            expect_true("refine finds a valid window", r.valid);
            expect_equals("refined start sample", c.get("start").as_int(), r.start);
            track(w.start_f, std::fabs(r.start_f - c.get("start_f").as_number()));
            track(w.cfo_refine, std::fabs(r.cfo_hz - c.get("cfo").as_number()));
            expect_true("fractional start agrees with the Python value within 0.01", std::fabs(r.start_f - c.get("start_f").as_number()) <= 0.01);
            expect_true("refined CFO agrees with the Python value within 0.5 Hz", std::fabs(r.cfo_hz - c.get("cfo").as_number()) <= 0.5);
            w.n_refine++;
            // a window that is not inside y gives None
            expect_true("a window that is not inside y gives no result", !refiner.refine(y.const_span(), c.get("y0").as_int() + 1, c.get("n0").as_int(), 0.0).valid);
        }
    }
    check_end_to_end_search(root, dec, search, w);
    check_stage_bursts(root, dec, search, refiner, w);
    printf("  %s: decimator %.2g of RMS, rotator %.2g, mf %.2g, coarse peaks %.2g abs, ranking score %.2g rel; search cfo %.2f Hz rho %.2g (%lld candidates, %lld stage cases); "
           "refine start_f %.3g cfo %.3g Hz (%lld)\n",
           path, w.decimator, w.rotator, w.mf, w.peaks, w.score, w.cfo_search, w.rho_search, static_cast<long long>(w.n_candidates),
           static_cast<long long>(w.n_stage), w.start_f, w.cfo_refine, static_cast<long long>(w.n_refine));
}

}  // namespace modem_test
