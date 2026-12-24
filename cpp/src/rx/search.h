// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Burst search v2 (ADR 0025; analysis/rx_v1_search.py: rank_hypotheses, rotator, mf_grid, mf_at, _rho, coarse, fine, _cells, search_edge,
// detect) on the decimated stream z (56.6 kS/s, complex float32; make it with rx/decimator.h). Default options only (no `progressive`,
// no rank_after / rank_before, ratio 1.15, win 8 ms, coh_threshold 0.3, search 60, top_k 2, 128 bins, 3 cells): the study options are not ported.
//
// Rule 1 of the streaming-ready design: every function handles one unit (one edge, one ranking, one coarse map) and keeps nothing between
// calls; the object holds constant tables (band weights, matched filter, preamble, FFT plans) and scratch sized in create(). The only
// state of a whole-stream pass is the candidate list of detect() (batch: a loop variable, the merge rule is merge_candidate()).
// All positions are absolute: z0 is the absolute decimated index of z[0] (0 in batch use); n0 and edge are absolute INPUT indices (226.4 kS/s).
#ifndef MODEM_RX_SEARCH_H
#define MODEM_RX_SEARCH_H

#include <complex>
#include <cstdint>

#include "base/buffer.h"
#include "base/error_or.h"
#include "base/span.h"
#include "dsp/fft.h"
#include "rx/power_edges.h"

namespace modem {

static constexpr int32_t SEARCH_HYPS = 9;
static constexpr int32_t SEARCH_NPSD = 2048;       // ranking periodograms
static constexpr int32_t SEARCH_NFFT = 128;        // coarse bins
static constexpr int32_t SEARCH_FINE_BINS = 1024;
static constexpr int32_t SEARCH_RANK_AFTER = 2048;   // decimated samples after the edge
static constexpr int32_t SEARCH_RANK_BEFORE = 1024;
static constexpr int32_t SEARCH_SYMBOLS = 60;        // SEARCH: half width of the coarse timing search in symbols
static constexpr int32_t SEARCH_SPSD = 8;            // decimated samples per base symbol
static constexpr int32_t SEARCH_COARSE_POSITIONS = 2 * SEARCH_SYMBOLS * 4 + 1;   // 481 quarter-symbol positions
static constexpr int32_t SEARCH_MF_TAPS = 129;
static constexpr int32_t SEARCH_MAX_CELLS = 3;
static constexpr int32_t SEARCH_ROT_BLOCK = 1024;
static constexpr int32_t SEARCH_MERGE_DISTANCE = 64 * 32;   // input samples
static constexpr double SEARCH_COH_THRESHOLD = 0.3;
static constexpr double SEARCH_FINE_RATIO = 0.85;
static constexpr double SEARCH_CELL_KEEP = 0.6;

struct SearchCell {
    int64_t n0;      // input index of preamble symbol 0 (multiple of 4)
    double cfo_hz;
    double rho;      // float32 value, stored as double
};

struct SearchCandidate {
    int64_t edge;
    int32_t n_cells;
    SearchCell cells[SEARCH_MAX_CELLS];
    Span<SearchCell> cell_span() { return Span<SearchCell>(cells, SEARCH_MAX_CELLS); }   // the cells as a view (for search_edge / search_ranked)
};

struct Ranking {
    int32_t order[SEARCH_HYPS];    // hypothesis indices, best first
    double score[SEARCH_HYPS];
    int32_t band;                  // hypothesis with the most power after the edge
};

struct DetectResult {
    int32_t count;                // candidates written to the output list
    int32_t edges_dropped;        // power edges beyond the capacity of the edge list (not searched)
    int32_t candidates_dropped;   // candidates that found the output list full (not merged)
    bool dropped() const { return edges_dropped > 0 || candidates_dropped > 0; }
};

class BurstSearch {
public:
    // max_z: longest decimated stream detect() is given; max_candidates: capacity of the candidate list.
    static ErrorOr<BurstSearch> create(int32_t max_z);
    BurstSearch(BurstSearch&& other);
    BurstSearch(const BurstSearch&) = delete;
    BurstSearch& operator=(const BurstSearch&) = delete;
    BurstSearch& operator=(BurstSearch&&) = delete;

    // rx_v1_search.detect(None, z=z): edges, search of every edge, candidate list. Returns the number of candidates written to `out`
    // and the number of edges and candidates dropped for lack of capacity (counted, not an error; the loop continues).
    ErrorOr<DetectResult> detect(Span<const std::complex<float>> z, int64_t z0, Span<SearchCandidate> out);

    // rx_v1_search.window_edges (see power_edges.h); the edge list of the last detect() is not kept.
    ErrorOr<WindowEdges> window_edges(Span<const std::complex<float>> z, int64_t z0, Span<int64_t> edges) {
        return m_edges.window_edges(z, z0, 8.0, 1.15, edges);
    }

    // rx_v1_search.search_edge(z, z0, edge): cells (capacity SEARCH_MAX_CELLS) best first; returns false for None, else n_cells >= 0 (0 = the empty list).
    // edge must be a multiple of 4 (always, for edges from window_edges).
    ErrorOr<bool> search_edge(Span<const std::complex<float>> z, int64_t z0, int64_t edge, Span<SearchCell> cells, int32_t& n_cells);

    // The part of search_edge after the ranking (coarse maps of the ranked hypotheses, fine cells, best list), for the idle stage whose gate
    // sits between the two (analysis/idle_load_0054.py search_edge). search_edge() = rank_hypotheses() + search_ranked(). Same returns.
    ErrorOr<bool> search_ranked(Span<const std::complex<float>> z, int64_t z0, int64_t edge, const Ranking& rk, Span<SearchCell> cells, int32_t& n_cells);
    // The hypotheses a search of the ranking runs: dict.fromkeys(order[:2] + [band]); writes up to 3 indices to `hyps` and returns their number.
    static int32_t hypotheses(const Ranking& rk, Span<int32_t> hyps);

    // rx_v1_search.merge rule of detect(): appends `c` to list[0 .. count) or replaces the last entry; returns the new count.
    static int32_t merge_candidate(Span<SearchCandidate> list, int32_t count, const SearchCandidate& c);

    // ---- stage functions, public as comparison hooks (porting guide 3)
    // rx_v1_search.rank_hypotheses(z, z0, e) with the default windows; false = None (near the stream ends).
    bool rank_hypotheses(Span<const std::complex<float>> z, int64_t z0, int64_t e, Ranking& result);
    // rx_v1_search.rotator(n, f, m0): exp(-2j pi f (m0 + k) / 56600), f an integer in Hz (the nine hypotheses).
    static void rotator(Span<std::complex<float>> out, int32_t f_hz, int64_t m0);
    // rx_v1_search.mf_grid: matched filter after derotation at decimated indices start + step j, j < count; false = None.
    bool mf_grid(Span<const std::complex<float>> z, int64_t z0, int32_t f_hz, int64_t start, int32_t count, int32_t step, Span<std::complex<float>> out);
    // rx_v1_search.coarse(z, z0, c, f_h): peak rho over the 128 bins of each of the 481 positions (rho.max(1)); false = None.
    bool coarse(Span<const std::complex<float>> z, int64_t z0, int64_t c, int32_t f_hz, Span<float> row_peaks);
    // rx_v1_search.fine(z, z0, n, f_h): decimated index, cfo, rho.
    void fine(Span<const std::complex<float>> z, int64_t z0, int64_t n, int32_t f_hz, int64_t& index, double& cfo_hz, double& rho);
    // rx_v1_search._cells(z, z0, f_h, pos, rho, 3): `row_peaks` of the coarse map around centre c; cells best first.
    int32_t cells(Span<const std::complex<float>> z, int64_t z0, int32_t f_hz, int64_t c, Span<const float> row_peaks, Span<SearchCell> out);
    // the band weight table (9 x 2048) and the matched filter taps, for the vectors
    Span<const float> band_weights() const { return m_band_weights.const_span(); }
    Span<const float> mf_taps() const { return m_mf.const_span(); }

private:
    BurstSearch(PowerEdges&& edges, Fft&& fft_rank, Fft&& fft_coarse, Fft&& fft_fine, Buffer<float>&& band, Buffer<float>&& mf,
                Buffer<std::complex<float>>&& pre_conj, Buffer<std::complex<float>>&& spec_a, Buffer<std::complex<float>>&& spec_b,
                Buffer<std::complex<float>>&& seg, Buffer<std::complex<float>>&& rot, Buffer<std::complex<float>>&& mfo,
                Buffer<std::complex<float>>&& row, Buffer<std::complex<float>>&& row_out, Buffer<float>&& maps, Buffer<int64_t>&& edge_list);

    void derotate(Span<const std::complex<float>> z, int64_t z0, int32_t f_hz, int64_t lo, int64_t hi);   // m_seg := z[lo, hi) x rotator
    double mf_at_index(int64_t index, int64_t lo, std::complex<float>& out) const;

    PowerEdges m_edges;
    Fft m_fft_rank, m_fft_coarse, m_fft_fine;
    Buffer<float> m_band_weights;   // 9 x 2048
    Buffer<float> m_mf;             // 129 taps, plain RRC at 8 sps
    Buffer<std::complex<float>> m_pre_conj;   // conj(PREAMBLE), 64
    Buffer<std::complex<float>> m_spec_a, m_spec_b;   // 2048
    Buffer<std::complex<float>> m_seg, m_rot, m_mfo;  // derotated segment, rotator, matched filter outputs
    Buffer<std::complex<float>> m_row, m_row_out;     // 64 (padded into 1024), 1024
    Buffer<float> m_maps;           // 3 coarse maps of 481 row peaks + their maxima
    Buffer<int64_t> m_edge_list;
};

}  // namespace modem

#endif
