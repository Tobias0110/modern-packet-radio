// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Task 0073 item 5d: the C++ burst search v2 and fine timing / CFO (src/rx/) against the Python receiver on recordings written by
// analysis/rx_port_0073.py (differential run, one case file per chunk). Standalone program; also built with ASan + UBSan.
//   rx_port_check CASEFILE [--max-listed N]
// Case file (little endian), repeated until the end: int64 id, int32 n_samples, int32 n_edges, int32 n_groups, int32 pad, n_samples x (float32 re, im),
// n_edges x int64 (Python window_edges of the decimated stream), n_groups x group: int64 edge, int32 n_cells, int32 pad, 3 x (int64 n0, float64 cfo,
// float64 rho), int32 refine_valid, int32 pad, int64 start, float64 start_f, float64 cfo_refine (Python refine of the best cell of the group).
// Per case: C++ decimate -> window_edges -> detect, and refine of the Python best cell of every group (so the refine comparison is independent of
// search differences). Comparison: edge list, candidate count / edge / cell count / n0 (integer decisions: any difference is a FLIP), cfo and rho
// estimates (error distribution), refine start (integer), start_f and cfo. Output: MISMATCH lines (up to --max-listed) and one RESULT {...} line.
// Every decision mismatch is classified by the named float tie rule of tie_rule.h ("tie (float32 rule ...)" or a flip = FAIL); RESULT carries the tie counts per kind with the largest relative difference.
// Exit code 0 when no flip and no estimate outside the bound (cfo 6.91 Hz = one 1024-bin step, rho 1e-3, start_f 0.01, refine cfo 0.5 Hz), 1 otherwise, 2 on a file error.
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include "file_read.h"
#include "base/buffer.h"
#include "rx/decimator.h"
#include "rx/refine.h"
#include "rx/power_edges.h"
#include "rx/search.h"
#include "tie_rule.h"
#include "must.h"

using namespace modem;
using namespace port_check;
using namespace modem_tool;

namespace {

typedef std::complex<float> Cf;

struct Group {
    int64_t edge;
    int32_t n_cells;
    int64_t n0[3];
    double cfo[3];
    double rho[3];
    int32_t refine_valid;
    int64_t start;
    double start_f;
    double cfo_refine;
};


const int N_BINS = 8;   // cfo error histogram: 0, <1e-4, <1e-3, <1e-2, <1e-1, <1, <6.9, >= 6.9 Hz
int bin_of(double e) {
    if (e == 0.0) return 0;
    if (e < 1e-4) return 1;
    if (e < 1e-3) return 2;
    if (e < 1e-2) return 3;
    if (e < 1e-1) return 4;
    if (e < 1.0) return 5;
    if (e < 6.9) return 6;
    return 7;
}

}  // namespace

int main(int argc, char** argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: rx_port_check CASEFILE [--max-listed N]\n");
        return 2;
    }
    int max_listed = 20;
    bool verbose = false;
    for (int i = 2; i < argc; i++) {
        if (strcmp(argv[i], "--max-listed") == 0 && i + 1 < argc)
            max_listed = atoi(argv[++i]);
        else if (strcmp(argv[i], "--verbose") == 0)
            verbose = true;   // print the C++ and the Python cells / refine values of a mismatching candidate
    }
    FILE* f = fopen(argv[1], "rb");
    if (f == nullptr) {
        fprintf(stderr, "rx_port_check: cannot open %s\n", argv[1]);
        return 2;
    }
    const int32_t max_samples = 1 << 20;
    const int32_t max_z = max_samples / 4 + 4;
    Decimator dec = must(Decimator::create());
    BurstSearch search = must(BurstSearch::create(max_z));
    Refiner refiner = must(Refiner::create());
    Buffer<Cf> y = must(Buffer<Cf>::create(max_samples));
    Buffer<Cf> z = must(Buffer<Cf>::create(max_z));
    Buffer<int64_t> edges = must(Buffer<int64_t>::create(max_z / 100 + 8));
    Buffer<int64_t> py_edges = must(Buffer<int64_t>::create(max_z / 100 + 8));
    Buffer<SearchCandidate> cands = must(Buffer<SearchCandidate>::create(256));
    long cases = 0, bad_cases = 0, flips_edges = 0, flips_cand_count = 0, flips_cand_edge = 0, flips_cells = 0, flips_n0 = 0, flips_refine_start = 0;
    TieCounter tie_edge, tie_label, tie_cell_n0, tie_cell_count, tie_cand_count, tie_start;
    Buffer<double> sums = must(Buffer<double>::create(max_z));
    Buffer<double> ratio = must(Buffer<double>::create(max_z));
    long refine_valid_diff = 0, errors = 0, n_edges_total = 0, n_cand_total = 0, n_refine_total = 0, out_cfo = 0, out_rho = 0, out_startf = 0, out_cfo_ref = 0;
    long hist_cfo[N_BINS] = {0}, hist_cfo_ref[N_BINS] = {0};
    double max_rho = 0.0, max_cfo = 0.0, max_start_f = 0.0, max_cfo_ref = 0.0, sum_start_f = 0.0;
    int listed = 0;
    for (;;) {
        int64_t id;
        int32_t head[4];
        if (!read_bytes<8>(f, id))
            break;
        if (!read_bytes<16>(f, head)) {
            fprintf(stderr, "rx_port_check: truncated case header\n");
            return 2;
        }
        const int32_t n = head[0], n_edges = head[1], n_groups = head[2];
        if (n < 0 || n > max_samples || n_edges < 0 || n_edges > edges.size() || n_groups < 0 || n_groups > 256) {
            fprintf(stderr, "rx_port_check: bad case sizes\n");
            return 2;
        }
        // samples: float32 pairs in file order = std::complex<float> layout
        if (!read_span<sizeof(Cf)>(f, y.slice(0, n)) || !read_span<8>(f, py_edges.slice(0, n_edges))) {
            fprintf(stderr, "rx_port_check: truncated case\n");
            return 2;
        }
        Group groups[256];
        for (int g = 0; g < n_groups; g++) {
            const NonNull<Group> gr(groups[g]);
            int32_t h2[2];
            bool ok = read_bytes<8>(f, gr->edge) && read_bytes<8>(f, h2);
            gr->n_cells = h2[0];
            for (int c = 0; c < 3; c++)
                ok = ok && read_bytes<8>(f, gr->n0[c]) && read_bytes<8>(f, gr->cfo[c]) && read_bytes<8>(f, gr->rho[c]);
            int32_t r2[2];
            ok = ok && read_bytes<8>(f, r2) && read_bytes<8>(f, gr->start) && read_bytes<8>(f, gr->start_f) && read_bytes<8>(f, gr->cfo_refine);
            gr->refine_valid = r2[0];
            if (!ok) {
                fprintf(stderr, "rx_port_check: truncated group\n");
                return 2;
            }
        }
        cases++;
        bool bad = false;
        auto note = [&](const char* what) {
            bad = true;
            if (listed < max_listed) {
                printf("MISMATCH case=%lld what=%s\n", static_cast<long long>(id), what);
                listed++;
            }
        };
        const Span<const Cf> ys(y.data(), n);
        const int32_t nz = decimated_length(n);
        dec.decimate(ys, z.span().slice(0, nz));
        const Span<const Cf> zs(z.data(), nz);
        auto ne = search.window_edges(zs, 0, edges.span());
        auto nc = search.detect(zs, 0, cands.span());
        if (ne.is_error() || nc.is_error()) {
            errors++;
            note("error");
            bad_cases++;
            continue;
        }
        n_edges_total += ne.value().count;
        // ---- power edges: any difference of the lists is classified by the float tie rule (tie_rule.h)
        if (!classify_edge_lists(zs, edges.const_span().slice(0, ne.value().count), py_edges.const_span().slice(0, n_edges), sums, ratio, tie_edge, verbose, static_cast<long long>(id))) {
            flips_edges++;
            note("edges");
        }
        // ---- candidates
        if (nc.value().count != n_groups) {
            // unmatched candidates (by edge) of either side: the decision variable is the rho of the best cell against the detection threshold 0.3 or
            // against the rho of a competing candidate within the merge distance
            bool all_ties = true;
            for (int side = 0; side < 2; side++) {
                const int32_t n_mine = side == 0 ? nc.value().count : n_groups;
                const int32_t n_other = side == 0 ? n_groups : nc.value().count;
                for (int32_t i = 0; i < n_mine; i++) {
                    const int64_t e_i = side == 0 ? cands[i].edge : groups[i].edge;
                    const int64_t n0_i = side == 0 ? cands[i].cells[0].n0 : groups[i].n0[0];
                    const double rho_i = side == 0 ? cands[i].cells[0].rho : groups[i].rho[0];
                    bool present = false;
                    for (int32_t j = 0; j < n_other; j++)
                        present = present || (side == 0 ? groups[j].edge : cands[j].edge) == e_i;
                    if (present)
                        continue;
                    double best_rel = tie_relative_difference(rho_i, modem::SEARCH_COH_THRESHOLD);
                    for (int32_t j = 0; j < n_mine; j++) {   // merge competitors in the same list and in the other
                        const int64_t n0_j = side == 0 ? cands[j].cells[0].n0 : groups[j].n0[0];
                        const double rho_j = side == 0 ? cands[j].cells[0].rho : groups[j].rho[0];
                        if (j != i && std::llabs(n0_j - n0_i) < SEARCH_MERGE_DISTANCE)
                            best_rel = std::fmin(best_rel, tie_relative_difference(rho_i, rho_j));
                    }
                    for (int32_t j = 0; j < n_other; j++) {
                        const int64_t n0_j = side == 0 ? groups[j].n0[0] : cands[j].cells[0].n0;
                        const double rho_j = side == 0 ? groups[j].rho[0] : cands[j].cells[0].rho;
                        if (std::llabs(n0_j - n0_i) < SEARCH_MERGE_DISTANCE)
                            best_rel = std::fmin(best_rel, tie_relative_difference(rho_i, rho_j));
                    }
                    const bool tie = best_rel < FLOAT_TIE_REL;
                    tie_cand_count.record(tie, best_rel);
                    all_ties = all_ties && tie;
                }
            }
            if (!all_ties) {
                flips_cand_count++;
                note("candidate_count");
            }
        } else {
            n_cand_total += nc.value().count;
            for (int g = 0; g < n_groups; g++) {
                const NonNull<const SearchCandidate> c(cands[g]);
                const NonNull<const Group> gr(groups[g]);
                if (c->edge != gr->edge) {
                    // The same preamble cell found from two power edges (merge rule): which edge survives depends on the rounding noise of rho
                    // (1e-16 in Python, 1e-7 in float32). Variable: rho of the (identical) best cell; the surviving edge label is only a stored metric
                    // (the secondary cells then come from the other edge's search and may differ: only the best cell is compared).
                    if (c->n_cells > 0 && gr->n_cells > 0 && c->cells[0].n0 == gr->n0[0] && std::fabs(c->cells[0].cfo_hz - gr->cfo[0]) <= 6.91) {
                        const double rel = tie_relative_difference(c->cells[0].rho, gr->rho[0]);
                        tie_label.record(rel < FLOAT_TIE_REL, rel);
                        if (rel < FLOAT_TIE_REL)
                            continue;
                    }
                    flips_cand_edge++;
                    note("candidate_edge");
                    continue;
                }
                if (c->n_cells != gr->n_cells) {
                    // the keep rule rho >= 0.6 rho[0]: the extra cell of the side with more cells against 0.6 x its best rho
                    const bool cpp_more = c->n_cells > gr->n_cells;
                    const int32_t k = cpp_more ? gr->n_cells : c->n_cells;
                    const double rho_extra = cpp_more ? c->cells[k].rho : gr->rho[k];
                    const double rho_best = cpp_more ? c->cells[0].rho : gr->rho[0];
                    const double rel = tie_relative_difference(rho_extra, SEARCH_CELL_KEEP * rho_best);
                    tie_cell_count.record(rel < FLOAT_TIE_REL && std::abs(c->n_cells - gr->n_cells) == 1, rel);
                    if (rel < FLOAT_TIE_REL && std::abs(c->n_cells - gr->n_cells) == 1)
                        continue;
                    flips_cells++;
                    note("cell_count");
                    continue;
                }
                for (int k = 0; k < c->n_cells; k++) {
                    if (c->cells[k].n0 != gr->n0[k]) {
                        // two cells of equal rho swap places (a float32 tie, e.g. fine timing n-1 / n / n+1): variable = rho of the cell at that rank
                        const double rel = tie_relative_difference(c->cells[k].rho, gr->rho[k]);
                        tie_cell_n0.record(rel < FLOAT_TIE_REL, rel);
                        if (rel < FLOAT_TIE_REL)
                            continue;
                        if (verbose)
                            printf("DETAIL case=%lld cell=%d cpp n0=%lld cfo=%.3f rho=%.9f python n0=%lld cfo=%.3f rho=%.9f\n", static_cast<long long>(id), k,
                                   static_cast<long long>(c->cells[k].n0), c->cells[k].cfo_hz, c->cells[k].rho, static_cast<long long>(gr->n0[k]), gr->cfo[k], gr->rho[k]);
                        flips_n0++;
                        note("cell_n0");
                        continue;
                    }
                    const double ec = std::fabs(c->cells[k].cfo_hz - gr->cfo[k]), er = std::fabs(c->cells[k].rho - gr->rho[k]);
                    hist_cfo[bin_of(ec)]++;
                    if (ec > max_cfo) max_cfo = ec;
                    if (er > max_rho) max_rho = er;
                    if (ec > 6.91) { out_cfo++; note("cfo_estimate"); }
                    if (er > 1e-3) { out_rho++; note("rho_estimate"); }
                }
            }
        }
        // refine of the Python best cell of every group
        for (int g = 0; g < n_groups; g++) {
            const NonNull<const Group> gr(groups[g]);
            const RefineResult r = refiner.refine(ys, 0, gr->n0[0], gr->cfo[0]);
            n_refine_total++;
            if (r.valid != (gr->refine_valid != 0)) {
                refine_valid_diff++;
                note("refine_valid");
                continue;
            }
            if (!r.valid)
                continue;
            if (r.start != gr->start && std::fabs(r.start_f - gr->start_f) < 1e-3) {
                // the correlation peak lies exactly between two samples (start_f = k + 0.5): either integer start is right. The decision variable is
                // the pair of correlation values at k and k + 1, equal within the float32 resolution; the checker sees start_f, whose distance
                // from k + 0.5 is about 2 x their relative difference, so the variable used is 2 x |frac(start_f) - 0.5| (largest of both sides).
                const double d_cpp = std::fabs(r.start_f - std::floor(r.start_f) - 0.5), d_py = std::fabs(gr->start_f - std::floor(gr->start_f) - 0.5);
                const double rel = 2.0 * std::fmax(d_cpp, d_py);
                tie_start.record(rel < FLOAT_TIE_REL, rel);
                if (rel < FLOAT_TIE_REL)
                    continue;
            }
            if (r.start != gr->start) {
                if (verbose)
                    printf("DETAIL case=%lld refine cpp start=%lld start_f=%.5f python start=%lld start_f=%.5f\n", static_cast<long long>(id), static_cast<long long>(r.start),
                           r.start_f, static_cast<long long>(gr->start), gr->start_f);
                flips_refine_start++;
                note("refine_start");
                continue;
            }
            const double es = std::fabs(r.start_f - gr->start_f), ec = std::fabs(r.cfo_hz - gr->cfo_refine);
            hist_cfo_ref[bin_of(ec)]++;
            sum_start_f += es;
            if (es > max_start_f) max_start_f = es;
            if (ec > max_cfo_ref) max_cfo_ref = ec;
            if (es > 0.01) { out_startf++; note("refine_start_f"); }
            if (ec > 0.5) { out_cfo_ref++; note("refine_cfo"); }
        }
        if (bad)
            bad_cases++;
    }
    fclose(f);
    printf("RESULT {\"cases\": %ld, \"bad_cases\": %ld, \"errors\": %ld, \"edges\": %ld, \"candidates\": %ld, \"refines\": %ld, "
           "\"edge_ties\": %ld, \"cell_ties\": %ld, \"start_ties\": %ld, \"tie_rule\": \"%s\", \"ties\": {\"power_edge\": [%ld, %.3g], \"candidate_edge_label\": [%ld, %.3g], \"cell_n0\": [%ld, %.3g], \"cell_count\": [%ld, %.3g], \"candidate_count\": [%ld, %.3g], \"refine_start\": [%ld, %.3g]}, \"flips\": {\"edges\": %ld, \"candidate_count\": %ld, \"candidate_edge\": %ld, \"cell_count\": %ld, \"cell_n0\": %ld, \"refine_start\": %ld, \"refine_valid\": %ld}, "
           "\"outside_bound\": {\"cfo_estimate\": %ld, \"rho_estimate\": %ld, \"refine_start_f\": %ld, \"refine_cfo\": %ld}, "
           "\"max_cfo_search_hz\": %.6g, \"max_rho_search\": %.6g, \"max_start_f\": %.6g, \"max_cfo_refine_hz\": %.6g, \"sum_start_f\": %.9g, "
           "\"hist_cfo_search\": [%ld, %ld, %ld, %ld, %ld, %ld, %ld, %ld], \"hist_cfo_refine\": [%ld, %ld, %ld, %ld, %ld, %ld, %ld, %ld]}\n",
           cases, bad_cases, errors, n_edges_total, n_cand_total, n_refine_total, tie_label.ties, tie_cell_n0.ties, tie_start.ties, FLOAT_TIE_NAME,
           tie_edge.ties, tie_edge.max_rel, tie_label.ties, tie_label.max_rel, tie_cell_n0.ties, tie_cell_n0.max_rel, tie_cell_count.ties, tie_cell_count.max_rel,
           tie_cand_count.ties, tie_cand_count.max_rel, tie_start.ties, tie_start.max_rel, flips_edges, flips_cand_count, flips_cand_edge, flips_cells, flips_n0,
           flips_refine_start, refine_valid_diff, out_cfo, out_rho, out_startf, out_cfo_ref, max_cfo, max_rho, max_start_f, max_cfo_ref, sum_start_f,
           hist_cfo[0], hist_cfo[1], hist_cfo[2], hist_cfo[3], hist_cfo[4], hist_cfo[5], hist_cfo[6], hist_cfo[7], hist_cfo_ref[0], hist_cfo_ref[1],
           hist_cfo_ref[2], hist_cfo_ref[3], hist_cfo_ref[4], hist_cfo_ref[5], hist_cfo_ref[6], hist_cfo_ref[7]);
    return bad_cases == 0 ? 0 : 1;
}
