// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Task 0074 item 5: the C++ idle chain (src/rx/: fused decimating filter, power edges, ranking, gates B and D, full search, merge) against the Python
// study code analysis/idle_load_0054.py (fused front end, GATES B / D, search_edge, detect) on recordings written by analysis/rx_port_0074.py.
//   idle_port_check CASEFILE [--max-listed N] [--verbose]
// Case file (little endian), repeated until the end: int64 id, int32 n_samples, int32 n_edges, int32 n_fused, int32 kind (0 noise only, 1 with bursts),
// n_samples x (float32 re, im) [the float32-rounded recording], n_fused x (float32 re, im) [Python fused stream], n_edges x edge record
// {int64 edge, int32 ranked, int32 has_stat, float64 stat, int32 cell_valid, int32 pad, int64 n0, float64 cfo, float64 rho, int32 hyp[3] [ranking: order[0], order[1], band], int32 n_hyp, float64 score[9]}
// [ranked / stat: ranking and gate statistic; the cell is the best cell of the FULL search of that edge, run without a gate (the gate only removes searches)],
// then for the three candidate lists (gate off, B, D): int32 n, int32 pad, n x {int64 edge, int64 n0, float64 cfo, float64 rho} [best cell of each candidate].
// Per case the C++ chain runs on the recording; every integer decision that differs from Python is classified by the named float tie rule (tie_rule.h):
// "tie (float32 rule, answers page section 7: decision variables differ by < 1e-6 relative)" or FAIL. Named ties of upstream decisions the case file does not carry
// (tie_rule.h): the order of the ranking (scores), the band hypothesis (band power after the edge, direct DFT in double on either stream: `ranking_band`), the coarse-peak
// argmax of the cell selection (two coarse rows of one hypothesis map within 1e-6: the C++ selection re-run with the pair reversed gives Python's cell: `cell_peak_row`). Compared: the fused stream (1e-4 of the RMS),
// the power edges, the ranking existence, the gate statistic (1e-3 relative) and the pass / fail decision of B (0.20) and D (0.17), the cell found by the
// full search of each edge (n0 exact, rho 1e-3, cfo 6.9 Hz), the three candidate lists. Output: MISMATCH lines and one RESULT {...} line.
// Exit code 0 when no flip and no estimate outside its bound, 1 otherwise, 2 on a file error.
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include "file_read.h"
#include "base/buffer.h"
#include "rx/fused_filter.h"
#include "rx/idle_search.h"
#include "tie_rule.h"
#include "must.h"

using namespace modem;
using namespace port_check;
using namespace modem_tool;

namespace {

typedef std::complex<float> Cf;

struct EdgeRec {
    int64_t edge;
    int32_t ranked, has_stat;
    double stat;
    int32_t cell_valid, pad;
    int64_t n0;
    double cfo, rho;
    int32_t hyp[3];      // Python ranking: best hypothesis, second best, band hypothesis (-1 when the edge has no ranking)
    int32_t n_hyp;       // 3 or 0
    double score[9];     // the nine ranking scores (band power after / before the edge)
};
static_assert(sizeof(EdgeRec) == 144, "case file edge record");

struct CandRec {
    int64_t edge, n0;
    double cfo, rho;
};


const int N_HIST = 500;   // gate statistic histogram: 500 bins of 0.002 in [0, 1), the last one also takes values >= 1
int hist_bin(double v) {
    const int b = static_cast<int>(v / 0.002);
    return b < 0 ? 0 : (b >= N_HIST ? N_HIST - 1 : b);
}

const IdleGateKind KINDS[3] = {IdleGateKind::Off, IdleGateKind::B, IdleGateKind::D};
const char* const KIND_NAMES[3] = {"off", "B", "D"};

}  // namespace

int main(int argc, char** argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: idle_port_check CASEFILE [--max-listed N] [--verbose]\n");
        return 2;
    }
    int max_listed = 20;
    bool verbose = false;
    for (int i = 2; i < argc; i++) {
        if (strcmp(argv[i], "--max-listed") == 0 && i + 1 < argc)
            max_listed = atoi(argv[++i]);
        else if (strcmp(argv[i], "--verbose") == 0)
            verbose = true;
    }
    FILE* f = fopen(argv[1], "rb");
    if (f == nullptr) {
        fprintf(stderr, "idle_port_check: cannot open %s\n", argv[1]);
        return 2;
    }
    const int32_t max_samples = 1 << 20;
    const int32_t max_z = max_samples / 4 + 4;
    FusedFilter fused = must(FusedFilter::create(4096));
    IdleSearch idle = must(IdleSearch::create(max_z, IdleGateKind::Off));
    Buffer<Cf> y = must(Buffer<Cf>::create(max_samples));
    Buffer<Cf> z_py = must(Buffer<Cf>::create(max_z));
    Buffer<Cf> z = must(Buffer<Cf>::create(max_z));
    Buffer<int64_t> edges = must(Buffer<int64_t>::create(max_z / 100 + 8));
    Buffer<int64_t> py_edges = must(Buffer<int64_t>::create(max_z / 100 + 8));
    Buffer<EdgeRec> recs = must(Buffer<EdgeRec>::create(max_z / 100 + 8));
    Buffer<CandRec> py_cands = must(Buffer<CandRec>::create(3 * 256));
    Buffer<SearchCandidate> cands = must(Buffer<SearchCandidate>::create(256));
    Buffer<double> sums = must(Buffer<double>::create(max_z));
    Buffer<double> ratio = must(Buffer<double>::create(max_z));
    long cases = 0, bad_cases = 0, errors = 0;
    long n_edges_total = 0, n_ranked = 0, n_gate_decisions = 0, n_cand_total[3] = {0, 0, 0}, n_cells_compared = 0;
    long flips_edges = 0, flips_ranked = 0, flips_has_stat = 0, flips_gate[2] = {0, 0}, flips_cell_n0 = 0, flips_cell_valid = 0, flips_cand_count[3] = {0, 0, 0},
         flips_cand_edge[3] = {0, 0, 0}, flips_cand_n0[3] = {0, 0, 0};
    long out_stat = 0, out_rho = 0, out_cfo = 0, out_fused = 0;
    TieCounter tie_edge, tie_gate[2], tie_cell_n0, tie_cell_row, tie_cand_count, tie_cand_label, tie_cand_n0, tie_ranking, tie_ranking_band;
    long downstream_of_ranking_tie = 0;
    double max_fused = 0.0, max_stat_rel = 0.0, max_rho = 0.0, max_cfo = 0.0;
    long hist_cpp[2][N_HIST] = {{0}}, hist_py[2][N_HIST] = {{0}};   // [kind: noise only, bursts]
    long gate_evals[2][2] = {{0, 0}, {0, 0}}, gate_pass_cpp[2][2] = {{0, 0}, {0, 0}}, gate_pass_py[2][2] = {{0, 0}, {0, 0}};   // [kind][gate B, D]
    double seconds[2] = {0.0, 0.0};
    long work_edges[2] = {0, 0}, work_searches[2][3] = {{0, 0, 0}, {0, 0, 0}}, work_maps[2][3] = {{0, 0, 0}, {0, 0, 0}};
    int listed = 0;
    for (;;) {
        int64_t id;
        int32_t head[4];
        if (!read_bytes<8>(f, id))
            break;
        if (!read_bytes<16>(f, head)) {
            fprintf(stderr, "idle_port_check: truncated case header\n");
            return 2;
        }
        const int32_t n = head[0], n_edges = head[1], n_fused = head[2], kind = head[3] != 0 ? 1 : 0;
        if (n < 0 || n > max_samples || n_edges < 0 || n_edges > edges.size() || n_fused != fused_length(n)) {
            fprintf(stderr, "idle_port_check: bad case sizes\n");
            return 2;
        }
        bool ok = read_span<sizeof(Cf)>(f, y.slice(0, n)) && read_span<sizeof(Cf)>(f, z_py.slice(0, n_fused)) &&
                  read_span<sizeof(EdgeRec)>(f, recs.slice(0, n_edges));
        for (int32_t i = 0; ok && i < n_edges; i++)
            py_edges[i] = recs[i].edge;
        int32_t n_py_cands[3] = {0, 0, 0};
        int32_t base_of[3] = {0, 0, 0};
        int32_t total_py = 0;
        for (int g = 0; ok && g < 3; g++) {
            int32_t h2[2];
            ok = read_bytes<8>(f, h2);
            if (!ok || h2[0] < 0 || total_py + h2[0] > py_cands.size()) {
                fprintf(stderr, "idle_port_check: bad candidate count\n");
                return 2;
            }
            n_py_cands[g] = h2[0];
            base_of[g] = total_py;
            ok = read_span<sizeof(CandRec)>(f, py_cands.slice(total_py, h2[0]));
            total_py += h2[0];
        }
        if (!ok) {
            fprintf(stderr, "idle_port_check: truncated case\n");
            return 2;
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
        // ---- fused stream
        const Span<const Cf> ys(y.data(), n);
        const int32_t nz = fused_length(n);
        if (fused.filter(ys, z.span().slice(0, nz)).is_error()) {
            errors++;
            note("error");
            bad_cases++;
            continue;
        }
        const Span<const Cf> zs(z.data(), nz);
        {
            double energy = 0.0, worst = 0.0;
            for (int32_t i = 0; i < nz; i++)
                energy += static_cast<double>(std::norm(z_py[i]));
            const double rms = std::sqrt(energy / (nz > 0 ? nz : 1));
            for (int32_t i = 0; i < nz && rms > 0.0; i++)
                worst = std::fmax(worst, std::hypot(static_cast<double>(z[i].real()) - z_py[i].real(), static_cast<double>(z[i].imag()) - z_py[i].imag()) / rms);
            max_fused = std::fmax(max_fused, worst);
            if (worst > 1e-4) {
                out_fused++;
                note("fused_stream");
            }
        }
        // ---- power edges (the full-search record of Python covers the edges of its list)
        idle.set_gate(IdleGateKind::Off);
        auto ne = idle.search().window_edges(zs, 0, edges.span());
        if (ne.is_error()) {
            errors++;
            note("error");
            bad_cases++;
            continue;
        }
        n_edges_total += ne.value().count;
        work_edges[kind] += ne.value().count;
        seconds[kind] += static_cast<double>(n) / 226400.0;
        if (!classify_edge_lists(zs, edges.const_span().slice(0, ne.value().count), py_edges.const_span().slice(0, n_edges), sums, ratio, tie_edge, verbose, static_cast<long long>(id))) {
            flips_edges++;
            note("edges");
        }
        // ---- per edge of the C++ list that Python also has: ranking, gate statistic, decisions of B and D, the cell of the full search
        IdleCounters before[3];
        bool case_has_ranking_tie = false;
        for (int32_t i = 0; i < ne.value().count; i++) {
            Nullable<const EdgeRec> found_rec;
            for (int32_t j = 0; j < n_edges; j++)
                if (recs[j].edge == edges[i])
                    found_rec = &recs[j];
            if (found_rec.is_null())
                continue;
            const NonNull<const EdgeRec> r = found_rec.get();
            SearchCell cells[SEARCH_MAX_CELLS];
            int32_t nc = 0;
            IdleEdgeInfo info;
            idle.set_gate(IdleGateKind::B);
            auto rb = idle.search_edge(zs, 0, edges[i], Span<SearchCell>(cells, SEARCH_MAX_CELLS), nc, info);
            if (rb.is_error()) {
                errors++;
                note("error");
                continue;
            }
            if (info.ranked != (r->ranked != 0)) {
                flips_ranked++;
                note("ranked");
                continue;
            }
            if (!info.ranked)
                continue;
            n_ranked++;
            // ranking: the two best hypotheses (order[0], order[1]; the search runs on them and on the band hypothesis) and the band hypothesis. A position of the
            // order that differs is a tie when the scores of the two hypotheses that swapped differ by less than the float rule (either side's values); the band
            // hypothesis is the argmax of the band power after the edge (not in the record): a different band is a `ranking_band` tie when the direct DFT in double gives
            // the two band powers within the float rule, else a FAIL. Everything downstream of
            // a ranking tie (the statistic, the gate decisions, the cell of the full search) is not comparable and is skipped; candidate differences of the case are
            // counted as consequences (downstream_of_ranking_tie).
            Ranking rk;
            {
                if (!idle.search().rank_hypotheses(zs, 0, edges[i] / 4, rk))
                    continue;
                bool order_differs = false, order_ties = true, band_differs = false, band_tie = true;
                double worst_rel = 0.0, band_rel = 0.0;
                for (int k = 0; k < 2; k++) {
                    if (rk.order[k] == r->hyp[k])
                        continue;
                    order_differs = true;
                    const double rel = std::fmin(tie_relative_difference(rk.score[rk.order[k]], rk.score[r->hyp[k]]), tie_relative_difference(r->score[rk.order[k]], r->score[r->hyp[k]]));
                    worst_rel = std::fmax(worst_rel, rel);
                    order_ties = order_ties && rel < FLOAT_TIE_REL;
                }
                if (rk.band != r->hyp[2]) {
                    // named tie "band power argmax": the band power after the edge of the two hypotheses (from the C++ stream and from the Python stream, either side's
                    // values as for the order) differs by less than the float rule
                    band_differs = true;
                    const Span<const Cf> zp(z_py.data(), nz);
                    const double pc_a = band_power_after(idle.search().band_weights(), rk.band, zs, edges[i] / 4), pc_b = band_power_after(idle.search().band_weights(), r->hyp[2], zs, edges[i] / 4);
                    const double pp_a = band_power_after(idle.search().band_weights(), rk.band, zp, edges[i] / 4), pp_b = band_power_after(idle.search().band_weights(), r->hyp[2], zp, edges[i] / 4);
                    band_rel = std::fmin(tie_relative_difference(pc_a, pc_b), tie_relative_difference(pp_a, pp_b));
                    band_tie = band_rel < FLOAT_TIE_REL;
                    if (verbose)
                        printf("DETAIL case=%lld edge %lld band %d (cpp) / %d (python): band power cpp-stream %.9g / %.9g, python-stream %.9g / %.9g, rel %.3g\n", static_cast<long long>(id),
                               static_cast<long long>(edges[i]), rk.band, r->hyp[2], pc_a, pc_b, pp_a, pp_b, band_rel);
                }
                if (order_differs)
                    tie_ranking.record(order_ties, worst_rel);
                if (band_differs)
                    tie_ranking_band.record(band_tie, band_rel);
                if (order_differs || band_differs) {
                    if (order_ties && band_tie) {
                        case_has_ranking_tie = true;
                        continue;
                    }
                    flips_ranked++;
                    note("ranking");
                    if (verbose)
                        printf("DETAIL case=%lld edge %lld ranking: cpp order %d,%d band %d python %d,%d band %d (worst rel %.3g, band rel %.3g)\n", static_cast<long long>(id),
                               static_cast<long long>(edges[i]), rk.order[0], rk.order[1], rk.band, r->hyp[0], r->hyp[1], r->hyp[2], worst_rel, band_rel);
                    continue;
                }
            }
            if (info.has_stat != (r->has_stat != 0)) {
                flips_has_stat++;
                note("gate_statistic_present");
                continue;
            }
            // the cell of the full search (gate off: every ranked edge is searched)
            idle.set_gate(IdleGateKind::Off);
            SearchCell full[SEARCH_MAX_CELLS];
            int32_t n_full = 0;
            IdleEdgeInfo info_off;
            auto ro = idle.search_edge(zs, 0, edges[i], Span<SearchCell>(full, SEARCH_MAX_CELLS), n_full, info_off);
            if (ro.is_error()) {
                errors++;
                note("error");
                continue;
            }
            const bool cpp_has_cell = ro.value() && n_full > 0;
            if (cpp_has_cell != (r->cell_valid != 0)) {
                flips_cell_valid++;
                note("cell_valid");
            } else if (cpp_has_cell) {
                n_cells_compared++;
                if (full[0].n0 != r->n0) {
                    const double rel = tie_relative_difference(full[0].rho, r->rho);
                    double rel_row = 0.0;
                    if (rel < FLOAT_TIE_REL) {
                        tie_cell_n0.record(true, rel);
                    } else if (cell_explained_by_peak_tie(idle.search(), zs, edges[i], rk, r->n0, r->rho, rel_row)) {
                        tie_cell_row.record(true, rel_row);   // named tie "coarse-peak argmax" (tie_rule.h)
                        if (verbose)
                            printf("DETAIL case=%lld edge %lld cell: coarse-peak argmax tie (rows within %.3g relative): cpp n0=%lld rho=%.9f, python n0=%lld rho=%.9f\n", static_cast<long long>(id),
                                   static_cast<long long>(edges[i]), rel_row, static_cast<long long>(full[0].n0), full[0].rho, static_cast<long long>(r->n0), r->rho);
                    } else {
                        tie_cell_n0.record(false, rel);
                        flips_cell_n0++;
                        note("cell_n0");
                        if (verbose)
                            printf("DETAIL case=%lld edge %lld cpp n0=%lld rho=%.9f python n0=%lld rho=%.9f\n", static_cast<long long>(id), static_cast<long long>(edges[i]),
                                   static_cast<long long>(full[0].n0), full[0].rho, static_cast<long long>(r->n0), r->rho);
                    }
                } else {
                    const double er = std::fabs(full[0].rho - r->rho), ec = std::fabs(full[0].cfo_hz - r->cfo);
                    max_rho = std::fmax(max_rho, er);
                    max_cfo = std::fmax(max_cfo, ec);
                    if (er > 1e-3) { out_rho++; note("rho_estimate"); }
                    if (ec > 6.91) { out_cfo++; note("cfo_estimate"); }
                }
            }
            if (!info.has_stat)
                continue;
            const double rel_stat = r->stat > 0.0 ? std::fabs(info.stat - r->stat) / r->stat : std::fabs(info.stat - r->stat);
            max_stat_rel = std::fmax(max_stat_rel, rel_stat);
            if (rel_stat > 1e-3) {
                out_stat++;
                note("gate_statistic");
            }
            hist_cpp[kind][hist_bin(info.stat)]++;
            hist_py[kind][hist_bin(r->stat)]++;
            const double thr[2] = {IDLE_GATE_THRESHOLD_B, IDLE_GATE_THRESHOLD_D};
            for (int g = 0; g < 2; g++) {
                const bool pass_cpp = !(info.stat < thr[g]), pass_py = !(r->stat < thr[g]);
                n_gate_decisions++;
                gate_evals[kind][g]++;
                gate_pass_cpp[kind][g] += pass_cpp;
                gate_pass_py[kind][g] += pass_py;
                if (pass_cpp != pass_py) {
                    // decision variable: the statistic against the threshold (either side's value)
                    const double rel = std::fmin(tie_relative_difference(info.stat, thr[g]), tie_relative_difference(r->stat, thr[g]));
                    tie_gate[g].record(rel < FLOAT_TIE_REL, rel);
                    if (rel >= FLOAT_TIE_REL) {
                        flips_gate[g]++;
                        note(g == 0 ? "gate_B_decision" : "gate_D_decision");
                        if (verbose)
                            printf("DETAIL case=%lld edge %lld gate %s: cpp stat %.9f python stat %.9f threshold %.2f\n", static_cast<long long>(id),
                                   static_cast<long long>(edges[i]), g == 0 ? "B" : "D", info.stat, r->stat, thr[g]);
                    }
                }
            }
        }
        // ---- candidate lists of the three gate settings
        for (int g = 0; g < 3; g++) {
            idle.set_gate(KINDS[g]);
            idle.reset_counters();
            auto nc = idle.detect(zs, 0, cands.span());
            if (nc.is_error()) {
                errors++;
                note("error");
                continue;
            }
            const IdleCounters cnt = idle.counters();
            work_searches[kind][g] += cnt.searches;
            work_maps[kind][g] += cnt.coarse_maps;
            const int32_t n_py = n_py_cands[g];
            const Span<const CandRec> pc(py_cands.data() + base_of[g], n_py);
            n_cand_total[g] += n_py;
            bool all_ties = true;
            if (nc.value().count != n_py) {
                // unmatched candidates (by edge) against the detection threshold 0.3 and the merge competitors within 2048 samples
                for (int side = 0; side < 2; side++) {
                    const int32_t n_mine = side == 0 ? nc.value().count : n_py;
                    for (int32_t a = 0; a < n_mine; a++) {
                        const int64_t e_a = side == 0 ? cands[a].edge : pc[a].edge;
                        const int64_t n0_a = side == 0 ? cands[a].cells[0].n0 : pc[a].n0;
                        const double rho_a = side == 0 ? cands[a].cells[0].rho : pc[a].rho;
                        bool present = false;
                        for (int32_t b = 0; b < (side == 0 ? n_py : nc.value().count); b++)
                            present = present || (side == 0 ? pc[b].edge : cands[b].edge) == e_a;
                        if (present)
                            continue;
                        double best_rel = tie_relative_difference(rho_a, modem::SEARCH_COH_THRESHOLD);
                        for (int32_t b = 0; b < nc.value().count; b++)
                            if (!(side == 0 && b == a) && std::llabs(cands[b].cells[0].n0 - n0_a) < SEARCH_MERGE_DISTANCE)
                                best_rel = std::fmin(best_rel, tie_relative_difference(rho_a, cands[b].cells[0].rho));
                        for (int32_t b = 0; b < n_py; b++)
                            if (!(side == 1 && b == a) && std::llabs(pc[b].n0 - n0_a) < SEARCH_MERGE_DISTANCE)
                                best_rel = std::fmin(best_rel, tie_relative_difference(rho_a, pc[b].rho));
                        tie_cand_count.record(best_rel < FLOAT_TIE_REL, best_rel);
                        all_ties = all_ties && best_rel < FLOAT_TIE_REL;
                    }
                }
                if (!all_ties && case_has_ranking_tie) {
                    downstream_of_ranking_tie++;   // an upstream ranking tie changed the hypotheses of an edge: the candidate difference is its consequence
                } else if (!all_ties) {
                    flips_cand_count[g]++;
                    note("candidate_count");
                }
                continue;
            }
            for (int32_t a = 0; a < n_py; a++) {
                if (cands[a].cells[0].n0 != pc[a].n0 && cands[a].edge == pc[a].edge) {
                    const double rel = tie_relative_difference(cands[a].cells[0].rho, pc[a].rho);
                    tie_cand_n0.record(rel < FLOAT_TIE_REL, rel);
                    if (rel >= FLOAT_TIE_REL && case_has_ranking_tie)
                        downstream_of_ranking_tie++;
                    else if (rel >= FLOAT_TIE_REL) {
                        flips_cand_n0[g]++;
                        note("candidate_n0");
                    }
                    continue;
                }
                if (cands[a].edge != pc[a].edge) {
                    const bool same_cell = cands[a].cells[0].n0 == pc[a].n0 && std::fabs(cands[a].cells[0].cfo_hz - pc[a].cfo) <= 6.91;
                    const double rel = tie_relative_difference(cands[a].cells[0].rho, pc[a].rho);
                    if (same_cell) {
                        tie_cand_label.record(rel < FLOAT_TIE_REL, rel);
                        if (rel < FLOAT_TIE_REL)
                            continue;
                    }
                    if (case_has_ranking_tie) {
                        downstream_of_ranking_tie++;
                        continue;
                    }
                    flips_cand_edge[g]++;
                    note("candidate_edge");
                    continue;
                }
                const double er = std::fabs(cands[a].cells[0].rho - pc[a].rho), ec = std::fabs(cands[a].cells[0].cfo_hz - pc[a].cfo);
                max_rho = std::fmax(max_rho, er);
                max_cfo = std::fmax(max_cfo, ec);
                if (er > 1e-3) { out_rho++; note("rho_estimate"); }
                if (ec > 6.91) { out_cfo++; note("cfo_estimate"); }
            }
        }
        (void)before;
        if (bad)
            bad_cases++;
    }
    fclose(f);
    printf("RESULT {\"cases\": %ld, \"bad_cases\": %ld, \"errors\": %ld, \"tie_rule\": \"%s\", \"edges\": %ld, \"ranked_edges\": %ld, \"gate_decisions\": %ld, \"cells_compared\": %ld, "
           "\"candidates\": [%ld, %ld, %ld], "
           "\"ties\": {\"power_edge\": [%ld, %.3g], \"gate_B\": [%ld, %.3g], \"gate_D\": [%ld, %.3g], \"cell_n0\": [%ld, %.3g], \"cell_peak_row\": [%ld, %.3g], \"candidate_count\": [%ld, %.3g], "
           "\"candidate_edge_label\": [%ld, %.3g], \"candidate_n0\": [%ld, %.3g], \"ranking\": [%ld, %.3g], \"ranking_band\": [%ld, %.3g]}, \"downstream_of_ranking_tie\": %ld, "
           "\"flips\": {\"edges\": %ld, \"ranked\": %ld, \"gate_statistic_present\": %ld, \"gate_B\": %ld, \"gate_D\": %ld, \"cell_n0\": %ld, \"cell_valid\": %ld, "
           "\"candidate_count\": [%ld, %ld, %ld], \"candidate_edge\": [%ld, %ld, %ld], \"candidate_n0\": [%ld, %ld, %ld]}, "
           "\"outside_bound\": {\"gate_statistic\": %ld, \"rho\": %ld, \"cfo\": %ld, \"fused_stream\": %ld}, "
           "\"max_fused_rel_rms\": %.6g, \"max_stat_rel\": %.6g, \"max_rho\": %.6g, \"max_cfo_hz\": %.6g, ",
           cases, bad_cases, errors, FLOAT_TIE_NAME, n_edges_total, n_ranked, n_gate_decisions, n_cells_compared, n_cand_total[0], n_cand_total[1], n_cand_total[2], tie_edge.ties,
           tie_edge.max_rel, tie_gate[0].ties, tie_gate[0].max_rel, tie_gate[1].ties, tie_gate[1].max_rel, tie_cell_n0.ties, tie_cell_n0.max_rel, tie_cell_row.ties, tie_cell_row.max_rel, tie_cand_count.ties,
           tie_cand_count.max_rel, tie_cand_label.ties, tie_cand_label.max_rel, tie_cand_n0.ties, tie_cand_n0.max_rel, tie_ranking.ties, tie_ranking.max_rel, tie_ranking_band.ties, tie_ranking_band.max_rel, downstream_of_ranking_tie, flips_edges, flips_ranked, flips_has_stat, flips_gate[0],
           flips_gate[1], flips_cell_n0, flips_cell_valid, flips_cand_count[0], flips_cand_count[1], flips_cand_count[2], flips_cand_edge[0], flips_cand_edge[1], flips_cand_edge[2],
           flips_cand_n0[0], flips_cand_n0[1], flips_cand_n0[2], out_stat, out_rho, out_cfo, out_fused, max_fused, max_stat_rel, max_rho, max_cfo);
    printf("\"seconds\": [%.6f, %.6f], \"work_edges\": [%ld, %ld], \"work_searches\": [[%ld, %ld, %ld], [%ld, %ld, %ld]], \"work_coarse_maps\": [[%ld, %ld, %ld], [%ld, %ld, %ld]], "
           "\"gate_evals\": [[%ld, %ld], [%ld, %ld]], \"gate_pass_cpp\": [[%ld, %ld], [%ld, %ld]], \"gate_pass_py\": [[%ld, %ld], [%ld, %ld]], ",
           seconds[0], seconds[1], work_edges[0], work_edges[1], work_searches[0][0], work_searches[0][1], work_searches[0][2], work_searches[1][0], work_searches[1][1],
           work_searches[1][2], work_maps[0][0], work_maps[0][1], work_maps[0][2], work_maps[1][0], work_maps[1][1], work_maps[1][2], gate_evals[0][0], gate_evals[0][1],
           gate_evals[1][0], gate_evals[1][1], gate_pass_cpp[0][0], gate_pass_cpp[0][1], gate_pass_cpp[1][0], gate_pass_cpp[1][1], gate_pass_py[0][0], gate_pass_py[0][1],
           gate_pass_py[1][0], gate_pass_py[1][1]);
    for (int pass = 0; pass < 2; pass++) {
        printf("\"hist_%s\": [", pass == 0 ? "cpp" : "py");
        for (int k = 0; k < 2; k++) {
            printf("%s[", k == 0 ? "" : ", ");
            for (int b = 0; b < N_HIST; b++)
                printf("%s%ld", b == 0 ? "" : ",", pass == 0 ? hist_cpp[k][b] : hist_py[k][b]);
            printf("]");
        }
        printf("]%s", pass == 0 ? ", " : "");
    }
    printf("}\n");
    (void)KIND_NAMES;
    return bad_cases == 0 ? 0 : 1;
}
