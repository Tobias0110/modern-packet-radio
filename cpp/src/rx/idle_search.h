// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Idle detect of the C++ receiver (handoff section 12; analysis/idle_load_0054.py detect / search_edge with the gate): on the fused stream z
// (FusedFilter, 56.6 kS/s) power edges -> per edge the hypothesis ranking -> gate (off / B / D) -> the unchanged full search of BurstSearch
// for the edges that pass -> the merge rule of detect(). With the gate off it is rx_v1_search.detect(None, z = z); a gate only removes
// searches, so the candidates of a gated run are a subset of those without the gate.
//
// The object holds a BurstSearch (edges, ranking, coarse and fine search: unchanged), an IdleGate and the edge list; counters accumulate over
// the calls (reset_counters()). Rule 1 of the streaming-ready design as for BurstSearch: one unit (one edge) per call, nothing kept between calls
// except the counters; the candidate list of a whole-stream pass is merge_candidate(). The gate is switchable at run time (set_gate).
#ifndef MODEM_RX_IDLE_SEARCH_H
#define MODEM_RX_IDLE_SEARCH_H

#include <complex>
#include <cstdint>

#include "base/buffer.h"
#include "forward.h"
#include "rx/idle_gate.h"
#include "rx/search.h"

namespace modem {

// What the gate did with one edge (the info dict of idle_load_0054.search_edge).
struct IdleEdgeInfo {
    bool ranked;      // the ranking existed (false: near the stream ends, the edge is dropped before the gate)
    bool has_stat;    // the gate statistic existed (gate on and the map inside the stream); false: the edge is let through
    double stat;      // max over the ranked hypotheses of the peak rho
    bool gated;       // stat < threshold: no search
    double threshold;
};

// Per second-of-input work counters (idle_load_0054.Counters: edges, gate_calls, gate_pass, coarse_calls).
struct IdleCounters {
    int64_t edges;             // power edges
    int64_t ranked;            // edges with a ranking
    int64_t gate_evaluations;  // edges with a gate statistic
    int64_t gate_passes;       // of them: statistic >= threshold
    int64_t searches;          // full searches run (edges that were not gated, including the edges let through)
    int64_t coarse_maps;       // coarse maps of those searches (2 or 3 hypotheses each: the '61 coarse searches per second' of idle-load-0054.md section 1)
    int64_t candidates;        // candidates of the merged list
    int64_t edges_dropped;     // edges beyond the capacity of the edge list (not searched)
    int64_t candidates_dropped;   // candidates that found the output list full
};

class IdleSearch {
public:
    // max_z: the longest decimated stream detect() is given. The gate starts as `kind`.
    static ErrorOr<IdleSearch> create(int32_t max_z, IdleGateKind kind);
    IdleSearch(IdleSearch&& other);
    IdleSearch(const IdleSearch&) = delete;
    IdleSearch& operator=(const IdleSearch&) = delete;
    IdleSearch& operator=(IdleSearch&&) = delete;

    void set_gate(IdleGateKind kind) { m_kind = kind; }
    IdleGateKind gate_kind() const { return m_kind; }

    // idle_load_0054.detect(z, gate): edges, search of every edge, candidate list; returns the number of candidates written to `out` and the dropped edges and candidates (also added to the counters).
    ErrorOr<DetectResult> detect(Span<const std::complex<float>> z, int64_t z0, Span<SearchCandidate> out);

    // idle_load_0054.search_edge(z, edge, gate, ...): false = None (no ranking, or gated), else n_cells >= 0. edge a multiple of 4.
    ErrorOr<bool> search_edge(Span<const std::complex<float>> z, int64_t z0, int64_t edge, Span<SearchCell> cells, int32_t& n_cells, IdleEdgeInfo& info);

    // The gate decision of one edge after its ranking (stage 12 alone): statistic over the hypotheses of `rk`, compared with the threshold of the
    // current gate kind. Returns true when the search runs (gate off, statistic missing, or statistic >= threshold). Counters are updated.
    bool gate_edge(Span<const std::complex<float>> z, int64_t z0, int64_t edge, const Ranking& rk, IdleEdgeInfo& info);

    BurstSearch& search() { return m_search; }
    IdleGate& gate() { return m_gate; }
    const IdleCounters& counters() const { return m_counters; }
    void reset_counters();

private:
    IdleSearch(BurstSearch&& search, IdleGate&& gate, Buffer<int64_t>&& edges, IdleGateKind kind);

    BurstSearch m_search;
    IdleGate m_gate;
    Buffer<int64_t> m_edges;
    IdleGateKind m_kind;
    IdleCounters m_counters;
};

}  // namespace modem

#endif
