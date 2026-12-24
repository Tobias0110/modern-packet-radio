// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "rx/idle_search.h"

#include <utility>

#include "modem_constants.h"

namespace modem {

typedef std::complex<float> Cf;

IdleSearch::IdleSearch(BurstSearch&& search, IdleGate&& gate, Buffer<int64_t>&& edges, IdleGateKind kind)
    : m_search(std::move(search)), m_gate(std::move(gate)), m_edges(std::move(edges)), m_kind(kind), m_counters() {}

IdleSearch::IdleSearch(IdleSearch&& other)
    : m_search(std::move(other.m_search)), m_gate(std::move(other.m_gate)), m_edges(std::move(other.m_edges)), m_kind(other.m_kind),
      m_counters(other.m_counters) {}

ErrorOr<IdleSearch> IdleSearch::create(int32_t max_z, IdleGateKind kind) {
    auto search = BurstSearch::create(max_z);
    if (search.is_error())
        return search.error().reword(String::from_literal("IdleSearch: burst search"));
    auto gate = IdleGate::create();
    if (gate.is_error())
        return gate.error().reword(String::from_literal("IdleSearch: idle gate"));
    auto edges = TRY(Buffer<int64_t>::create(max_z / 100 + 8));
    return IdleSearch(search.release_value(), gate.release_value(), std::move(edges), kind);
}

void IdleSearch::reset_counters() { m_counters = IdleCounters(); }

bool IdleSearch::gate_edge(Span<const Cf> z, int64_t z0, int64_t edge, const Ranking& rk, IdleEdgeInfo& info) {
    info.has_stat = false;
    info.stat = 0.0;
    info.gated = false;
    info.threshold = idle_gate_threshold(m_kind);
    if (m_kind == IdleGateKind::Off)
        return true;
    const int64_t c = (edge + 256) / 4;   // as search_ranked
    int32_t hyps[3];
    const int32_t n_h = BurstSearch::hypotheses(rk, Span<int32_t>(hyps, 3));
    double stat = 0.0;
    for (int32_t i = 0; i < n_h; i++) {
        double rho;
        if (!m_gate.statistic(z, z0, c, static_cast<int32_t>(SEARCH_HYPOTHESES_HZ[hyps[i]]), rho))
            return true;   // near the stream ends the map does not exist: the gate lets the edge through
        if (i == 0 || rho > stat)
            stat = rho;
    }
    info.has_stat = true;
    info.stat = stat;
    m_counters.gate_evaluations++;
    if (stat < info.threshold) {
        info.gated = true;
        return false;
    }
    m_counters.gate_passes++;
    return true;
}

ErrorOr<bool> IdleSearch::search_edge(Span<const Cf> z, int64_t z0, int64_t edge, Span<SearchCell> cells, int32_t& n_cells, IdleEdgeInfo& info) {
    n_cells = 0;
    info.ranked = false;
    info.has_stat = false;
    info.stat = 0.0;
    info.gated = false;
    info.threshold = idle_gate_threshold(m_kind);
    if (edge % 4 != 0)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::from_literal("IdleSearch::search_edge: edge is not a multiple of 4")};
    Ranking rk;
    if (!m_search.rank_hypotheses(z, z0, edge / 4, rk))
        return false;
    info.ranked = true;
    m_counters.ranked++;
    if (!gate_edge(z, z0, edge, rk, info))
        return false;
    m_counters.searches++;
    int32_t hyps[3];
    m_counters.coarse_maps += BurstSearch::hypotheses(rk, Span<int32_t>(hyps, 3));
    return m_search.search_ranked(z, z0, edge, rk, cells, n_cells);
}

ErrorOr<DetectResult> IdleSearch::detect(Span<const Cf> z, int64_t z0, Span<SearchCandidate> out) {
    auto edge_scan = TRY(m_search.window_edges(z, z0, m_edges.span()));
    const int32_t n_edges = edge_scan.count;
    m_counters.edges += n_edges;
    m_counters.edges_dropped += edge_scan.dropped;
    int32_t count = 0, candidates_dropped = 0;
    for (int32_t i = 0; i < n_edges; i++) {
        SearchCandidate cand;
        cand.edge = m_edges[i];
        IdleEdgeInfo info;
        auto found = TRY(search_edge(z, z0, cand.edge, cand.cell_span(), cand.n_cells, info));
        if (found && cand.n_cells > 0 && cand.cells[0].rho >= SEARCH_COH_THRESHOLD) {
            if (count >= out.size()) {
                candidates_dropped++;
                continue;
            }
            count = BurstSearch::merge_candidate(out, count, cand);
        }
    }
    m_counters.candidates += count;
    m_counters.candidates_dropped += candidates_dropped;
    return DetectResult{count, edge_scan.dropped, candidates_dropped};
}

}  // namespace modem
