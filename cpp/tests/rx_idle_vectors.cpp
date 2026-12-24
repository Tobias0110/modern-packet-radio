// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// kind "rx_idle" of cpp/tests/vectors/rx_idle.json (tools/gen_cpp_rx_vectors.py, task 0074 item 4b). Test code only; called by vectors.test.cpp (suite Vectors).
#include <cmath>
#include <complex>
#include <cstdio>
#include <cstring>

#include "base/buffer.h"
#include "rx/fused_filter.h"
#include "modem_constants.h"
#include "rx/idle_search.h"
#include "rx_vectors.h"
#include "test_framework.h"

using namespace test_framework;

namespace modem_test {

using modem::Buffer;
using modem::FusedFilter;
using modem::IdleEdgeInfo;
using modem::IdleGateKind;
using modem::IdleSearch;
using modem::SearchCandidate;
using modem::SearchCell;
using modem::Span;
typedef std::complex<float> Cf;

namespace {

const double FUSED_BOUND = 1e-4;   // of the RMS (handoff section 12), float32 port
const double STAT_BOUND = 1e-3;    // relative
const double RHO_BOUND = 1e-3;
const double CFO_BOUND = 6.9;

struct IdleWorst {
    double fused = 0.0, stat = 0.0, probe = 0.0, rho = 0.0, cfo = 0.0, rank_score = 0.0;
    int64_t n_edges = 0, n_gated = 0, n_pass = 0, n_none = 0, n_candidates = 0, n_streams = 0;
};

void track(double& worst, double v) {
    if (v > worst)
        worst = v;
}

bool is_null(const JsonValue& v) { return v.is_valid() && v.type() == JsonType::NULL_VALUE; }

// an expected cell is absent when it is null or when its n0 is null (idle_stages.json writes the fields of a missing cell as null)
bool cell_absent(const JsonValue& v) { return !v.is_valid() || is_null(v) || is_null(v.get("n0")); }

// the record of one gate of one edge: {"pass", "cell": {...}} (rx_idle.json) or {"pass", "n0", "rho"} (idle_stages.json): the cell is then the record itself
JsonValue cell_of(const JsonValue& gate) { return gate.get("cell").is_valid() ? gate.get("cell") : gate; }

double xorshift_double(uint32_t& s) {
    s ^= s << 13;
    s ^= s >> 17;
    s ^= s << 5;
    return static_cast<double>(static_cast<float>(static_cast<double>(static_cast<int32_t>(s)) / 2147483648.0));
}

Buffer<Cf> cf_buffer(ptrdiff_t n) {
    return assert_ok("Buffer of complex samples", Buffer<Cf>::create(n));
}

// tools/gen_cpp_rx_vectors.py amp_noise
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

double rms_of(Span<const Cf> x) {
    double s = 0.0;
    for (ptrdiff_t i = 0; i < x.size(); i++)
        s += static_cast<double>(std::norm(x[i]));
    return x.size() > 0 ? std::sqrt(s / static_cast<double>(x.size())) : 0.0;
}

// FusedFilter over a whole array in blocks of `block` (the stream form, state + advance + finish), the output in a buffer of ceil(n / 4)
Buffer<Cf> fused_stream(Span<const Cf> y, int32_t block) {
    FusedFilter f = assert_ok("FusedFilter for the block size", FusedFilter::create(block));
    Buffer<Cf> z = cf_buffer(modem::fused_length(static_cast<int32_t>(y.size())));
    ptrdiff_t done = 0;
    for (ptrdiff_t pos = 0; pos < y.size(); pos += block) {
        const ptrdiff_t len = y.size() - pos < block ? y.size() - pos : block;
        auto got = f.advance(Span<const Cf>(y.data() + pos, len), z.span().slice(done, z.size() - done));
        assert_no_error("FusedFilter::advance", got);
        done += got.value();
    }
    done += f.finish(z.span().slice(done, z.size() - done));
    expect_equals("the fused stream has the predicted length", z.size(), done);
    return z;
}

double compare_streams(Span<const Cf> got, Span<const Cf> expected_cf) {
    const double r = rms_of(expected_cf);
    double worst = 0.0;
    expect_equals("length of the stream", expected_cf.size(), got.size());
    for (ptrdiff_t i = 0; i < got.size() && i < expected_cf.size(); i++)
        worst = std::fmax(worst, std::hypot(got[i].real() - expected_cf[i].real(), got[i].imag() - expected_cf[i].imag()) / r);
    return worst;
}

const IdleGateKind KINDS[2] = {IdleGateKind::B, IdleGateKind::D};
const char* const KIND_NAMES[2] = {"B", "D"};

// the cell of one edge of the expected side: {"n0", "cfo"|"cfo_hz", "rho"} or null / missing
void compare_cell(const SearchCell& got, const JsonValue& want, IdleWorst& w, const char* what) {
    expect_equals("start sample n0 of the cell", want.get("n0").as_int(), got.n0);
    const JsonValue cfo_value = want.get("cfo").is_valid() ? want.get("cfo") : want.get("cfo_hz");   // idle_stages.json has no cfo for the gated records
    const double cfo = cfo_value.is_valid() ? cfo_value.as_number() : got.cfo_hz;
    track(w.cfo, std::fabs(got.cfo_hz - cfo));
    track(w.rho, std::fabs(got.rho - want.get("rho").as_number()));
    if (!(std::fabs(got.cfo_hz - cfo) <= CFO_BOUND) || !(std::fabs(got.rho - want.get("rho").as_number()) <= RHO_BOUND))
        fprintf(stderr, "  %s: cfo %.3f vs %.3f, rho %.6f vs %.6f\n", what, got.cfo_hz, cfo, got.rho, want.get("rho").as_number());
    expect_true("CFO of the cell agrees with the Python CFO within the bound", std::fabs(got.cfo_hz - cfo) <= CFO_BOUND);
    expect_true("rho of the cell agrees with the Python rho within the bound", std::fabs(got.rho - want.get("rho").as_number()) <= RHO_BOUND);
}

void compare_candidates(IdleSearch& idle, Span<const Cf> z, const JsonValue& want, IdleWorst& w, const char* what) {
    Buffer<SearchCandidate> out = assert_ok("Buffer for the search candidates", Buffer<SearchCandidate>::create(64));
    auto n = idle.detect(z, 0, out.span());
    assert_no_error("IdleSearch::detect", n);
    if (n.value().count != want.count())
        fprintf(stderr, "  %s: %d candidates, expected %d\n", what, n.value().count, static_cast<int>(want.count()));
    expect_equals("number of candidates", want.count(), n.value().count);
    for (int32_t k = 0; k < n.value().count && k < want.count(); k++) {
        expect_equals("edge of candidate k", want.at(k).get("edge").as_int(), out[k].edge);
        assert_true("candidate k has at least one cell", out[k].n_cells > 0);
        compare_cell(out[k].cells[0], want.at(k), w, what);
        w.n_candidates++;
    }
}

// one edge of a stream against the Python record of both gates and of the ungated search
void compare_edge_decisions(IdleSearch& idle, Span<const Cf> z, int64_t edge, const JsonValue& off, const JsonValue& b, const JsonValue& d, const JsonValue& stat,
                            bool ranked, IdleWorst& w, const char* what) {
    SearchCell cells[modem::SEARCH_MAX_CELLS];
    int32_t nc = 0;
    IdleEdgeInfo info;
    idle.set_gate(IdleGateKind::Off);
    auto r_off = idle.search_edge(z, 0, edge, Span<SearchCell>(cells, modem::SEARCH_MAX_CELLS), nc, info);
    assert_no_error("search_edge with the gate off", r_off);
    expect_equals("the edge is ranked as in the Python record", ranked, info.ranked);
    if (!ranked)
        return;
    if (cell_absent(off)) {
        expect_true("a missing Python cell gives no cell with the gate off", !r_off.value() || nc == 0);
    } else {
        assert_true("an expected cell gives a cell with the gate off", r_off.value() && nc > 0);
        compare_cell(cells[0], off, w, what);
    }
    const JsonValue gates[2] = {b, d};
    for (int32_t g = 0; g < 2; g++) {
        idle.set_gate(KINDS[g]);
        auto r = idle.search_edge(z, 0, edge, Span<SearchCell>(cells, modem::SEARCH_MAX_CELLS), nc, info);
        assert_no_error(std::string("search_edge with gate ") + KIND_NAMES[g], r);
        w.n_edges++;
        expect_equals("the gate statistic is present as in the Python record", !is_null(stat), info.has_stat);
        if (info.has_stat && !is_null(stat)) {
            const double want = stat.as_number();
            track(w.stat, std::fabs(info.stat - want) / want);
            if (!(std::fabs(info.stat - want) <= STAT_BOUND * want))
                fprintf(stderr, "  %s gate %s: statistic %.7f vs %.7f\n", what, KIND_NAMES[g], info.stat, want);
            expect_true("gate statistic agrees with the Python statistic within the bound", std::fabs(info.stat - want) <= STAT_BOUND * want);
        } else {
            w.n_none++;
        }
        const bool pass = gates[g].get("pass").as_bool();
        expect_equals("the gate passes as in the Python record", pass, !info.gated);
        if (info.gated)
            w.n_gated++;
        else
            w.n_pass++;
        if (!pass) {
            expect_true("a gated edge gives no cell", !r.value());
        } else if (!cell_absent(cell_of(gates[g]))) {
            assert_true("an expected cell gives a cell", r.value() && nc > 0);
            compare_cell(cells[0], cell_of(gates[g]), w, what);
        } else {
            expect_true("a missing Python cell gives no cell", !r.value() || nc == 0);
        }
    }
}

// the stored recordings: fused stream from the input, edges, statistics at probe centres, decisions, v2 candidates
void check_stored(const JsonValue& root, IdleWorst& w) {
    const JsonDocument doc = assert_ok("parse the stored stage vectors", JsonDocument::parse_file(root.get("stored").as_string().chars()));
    const JsonValue cases = doc.root().get("cases");
    IdleSearch idle = assert_ok("IdleSearch", IdleSearch::create(8192, IdleGateKind::B));
    for (int32_t i = 0; i < cases.count(); i++) {
        const JsonValue c = cases.member_value(i);
        char path[512];
        snprintf(path, sizeof path, "sim/vectors/stages/%s", c.get("input_file").as_string().chars());
        const Buffer<Cf> y = assert_ok(std::string("read ") + path, read_cf32(path));
        snprintf(path, sizeof path, "sim/vectors/stages/%s", c.get("fused_file").as_string().chars());
        const Buffer<Cf> z_stored = assert_ok(std::string("read ") + path, read_cf32(path));
        // the stream form in three block sizes: all bit-identical to each other, within 1e-4 of the stored stream
        const Buffer<Cf> z = fused_stream(y.const_span(), 4096);
        const Buffer<Cf> z1 = fused_stream(y.const_span(), 97);
        expect_true("the fused streams of the block sizes 4096 and 97 are bit-identical", z.size() == z1.size() && memcmp(z.data(), z1.data(), sizeof(Cf) * static_cast<size_t>(z.size())) == 0);
        expect_equals("length of the fused stream", c.get("n_fused").as_int(), z.size());
        track(w.fused, compare_streams(z.const_span(), z_stored.const_span()));
        // power edges, ranking score, decisions
        Buffer<int64_t> edges = assert_ok("Buffer for the power edges", Buffer<int64_t>::create(64));
        auto ne = idle.search().window_edges(z.const_span(), 0, edges.span());
        assert_no_error("window_edges of the fused stream", ne);
        const JsonValue want_edges = c.get("edges");
        expect_equals("number of power edges", want_edges.count(), ne.value().count);
        for (int32_t k = 0; k < ne.value().count && k < want_edges.count(); k++) {
            const JsonValue e = want_edges.at(k);
            expect_equals("position of power edge k", e.get("edge").as_int(), edges[k]);
            modem::Ranking rk;
            expect_true("rank_hypotheses succeeds at the edge", idle.search().rank_hypotheses(z.const_span(), 0, edges[k] / 4, rk));
            int32_t hyps[3];
            const int32_t n_h = modem::BurstSearch::hypotheses(rk, Span<int32_t>(hyps, 3));
            double top = 0.0;
            for (int32_t j = 0; j < n_h; j++)
                top = std::fmax(top, rk.score[hyps[j]]);
            track(w.rank_score, std::fabs(top - e.get("rank_score").as_number()) / e.get("rank_score").as_number());
            expect_true("ranking score agrees with the Python score within 1e-4 relative", std::fabs(top - e.get("rank_score").as_number()) <= 1e-4 * e.get("rank_score").as_number());
            compare_edge_decisions(idle, z.const_span(), edges[k], e.get("v2"), e.get("gate_B"), e.get("gate_D"), e.get("gate_B").get("stat"), true, w, path);
        }
        // the gate statistic at three search centres, nine hypotheses (the stored probes)
        const JsonValue probes = c.get("probes_gate_B");
        for (int32_t k = 0; k < probes.count(); k++) {
            const JsonValue p = probes.at(k);
            for (int32_t h = 0; h < modem::SEARCH_HYPS; h++) {
                char key[16];
                snprintf(key, sizeof key, "hyp%d", h);
                double rho = 0.0;
                expect_true("the gate statistic is computed at the probe centre", idle.gate().statistic(z.const_span(), 0, p.get("c").as_int(), static_cast<int32_t>(SEARCH_HYPOTHESES_HZ[h]), rho));
                const double want = p.get(key).as_number();
                track(w.probe, std::fabs(rho - want) / want);
                expect_true("gate statistic at the probe agrees with the Python value within the bound", std::fabs(rho - want) <= STAT_BOUND * want);
            }
        }
        // candidates: gate off = the v2 candidates of the fused stream; B and D: the same here (the bursts are far above both thresholds)
        const IdleGateKind all[3] = {IdleGateKind::Off, IdleGateKind::B, IdleGateKind::D};
        for (IdleGateKind kind : all) {
            idle.set_gate(kind);
            compare_candidates(idle, z.const_span(), c.get("v2_candidates"), w, path);
        }
        w.n_streams++;
    }
}

void check_gate_cases(const JsonValue& root, IdleWorst& w) {
    const JsonValue list = root.get("gate_cases");
    IdleSearch idle = assert_ok("IdleSearch", IdleSearch::create(8192, IdleGateKind::B));
    for (int32_t i = 0; i < list.count(); i++) {
        const JsonValue c = list.at(i);
        const modem::String name = c.get("name").as_string();
        const Buffer<Cf> z = make_amp_noise(static_cast<uint32_t>(c.get("x_seed").as_int()), c.get("profile"), static_cast<int32_t>(c.get("n").as_int()));
        Buffer<int64_t> edges = assert_ok("Buffer for the power edges", Buffer<int64_t>::create(64));
        auto ne = idle.search().window_edges(z.const_span(), 0, edges.span());
        assert_no_error("window_edges of the gate case", ne);
        const JsonValue want = c.get("edges");
        expect_equals("number of power edges", want.count(), ne.value().count);
        for (int32_t k = 0; k < ne.value().count && k < want.count(); k++) {
            const JsonValue e = want.at(k);
            expect_equals("position of power edge k", e.get("edge").as_int(), edges[k]);
            compare_edge_decisions(idle, z.const_span(), edges[k], e.get("off"), e.get("B"), e.get("D"), e.get("stat"),
                                   e.get("ranked").as_bool(), w, name.chars());
        }
        const IdleGateKind all[3] = {IdleGateKind::Off, IdleGateKind::B, IdleGateKind::D};
        const char* const names[3] = {"off", "B", "D"};
        for (int32_t g = 0; g < 3; g++) {
            idle.set_gate(all[g]);
            compare_candidates(idle, z.const_span(), c.get("candidates").get(names[g]), w, name.chars());
        }
        w.n_streams++;
    }
}

}  // namespace

void check_rx_idle(const JsonValue& root, const char* path) {
    IdleWorst w;
    // ---- the taps and an xorshift stream (the stream form with several block sizes)
    {
        const JsonValue f = root.get("fused");
        FusedFilter filter = assert_ok("FusedFilter", FusedFilter::create(64));
        assert_equals("number of FIR taps", f.get("taps").count(), modem::FUSED_TAPS);
        for (int32_t u = 0; u < modem::FUSED_TAPS; u++)
            expect_near("FIR tap u", f.get("taps").at(u).as_number(), filter.taps()[u], 1e-7);
        const int32_t n = static_cast<int32_t>(f.get("n").as_int());
        Buffer<Cf> y = cf_buffer(n);
        uint32_t s = static_cast<uint32_t>(f.get("x_seed").as_int());
        for (int32_t i = 0; i < n; i++) {
            const double re = xorshift_double(s);
            const double im = xorshift_double(s);
            y[i] = Cf(static_cast<float>(re), static_cast<float>(im));
        }
        const int32_t blocks[3] = {1, 17, 64};
        for (int32_t b : blocks) {
            const Buffer<Cf> z = fused_stream(y.const_span(), b);
            const JsonValue ez = f.get("z");
            expect_equals("number of stored values (re, im) of the fused stream", ez.count(), 2 * z.size());
            const double r = rms_of(z.const_span());
            double worst = 0.0;
            for (int32_t m = 0; m < z.size() && 2 * m + 1 < ez.count(); m++)
                worst = std::fmax(worst, std::hypot(z[m].real() - ez.at(2 * m).as_number(), z[m].imag() - ez.at(2 * m + 1).as_number()) / r);
            track(w.fused, worst);
            expect_true("fused stream agrees with the Python stream within the bound (of the RMS)", worst <= FUSED_BOUND);
        }
    }
    check_stored(root, w);
    check_gate_cases(root, w);
    expect_true("worst deviation of all fused streams within the bound", w.fused <= FUSED_BOUND);
    printf("  %s: fused stream %.2g of RMS (bound %.0e); %lld streams, %lld gate decisions (%lld gated, %lld passed, %lld without a statistic): statistic %.2g relative, "
           "probes %.2g, rank score %.2g; %lld candidates, rho %.2g, cfo %.2f Hz\n",
           path, w.fused, FUSED_BOUND, static_cast<long long>(w.n_streams), static_cast<long long>(w.n_edges), static_cast<long long>(w.n_gated),
           static_cast<long long>(w.n_pass), static_cast<long long>(w.n_none), w.stat, w.probe, w.rank_score, static_cast<long long>(w.n_candidates), w.rho, w.cfo);
}

}  // namespace modem_test
