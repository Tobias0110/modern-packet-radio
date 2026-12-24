// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "rx/search.h"

#include <cmath>
#include <utility>

#include "base/check.h"
#include "base/string.h"
#include "modem_constants.h"
#include "rx/idle_kernel.h"
#include "tx/pulse.h"
#include "tx/sequences.h"

namespace modem {

typedef std::complex<float> Cf;

namespace {

const int64_t FSD_INT = 56600;   // FS / 4
const int32_t MAP_STRIDE = SEARCH_COARSE_POSITIONS + 1;   // 481 row peaks + the map maximum
const int32_t MF_COUNT_COARSE = SEARCH_COARSE_POSITIONS + 4 * 63;   // 733 outputs at step 2
const int32_t L = SEARCH_MF_TAPS / 2;   // 64

int64_t floor_mod(int64_t a, int64_t m) {
    const int64_t r = a % m;
    return r < 0 ? r + m : r;
}

}  // namespace

BurstSearch::BurstSearch(PowerEdges&& edges, Fft&& fft_rank, Fft&& fft_coarse, Fft&& fft_fine, Buffer<float>&& band, Buffer<float>&& mf,
                         Buffer<Cf>&& pre_conj, Buffer<Cf>&& spec_a, Buffer<Cf>&& spec_b, Buffer<Cf>&& seg, Buffer<Cf>&& rot,
                         Buffer<Cf>&& mfo, Buffer<Cf>&& row, Buffer<Cf>&& row_out, Buffer<float>&& maps, Buffer<int64_t>&& edge_list)
    : m_edges(std::move(edges)), m_fft_rank(std::move(fft_rank)), m_fft_coarse(std::move(fft_coarse)), m_fft_fine(std::move(fft_fine)),
      m_band_weights(std::move(band)), m_mf(std::move(mf)), m_pre_conj(std::move(pre_conj)), m_spec_a(std::move(spec_a)),
      m_spec_b(std::move(spec_b)), m_seg(std::move(seg)), m_rot(std::move(rot)), m_mfo(std::move(mfo)), m_row(std::move(row)),
      m_row_out(std::move(row_out)), m_maps(std::move(maps)), m_edge_list(std::move(edge_list)) {}

BurstSearch::BurstSearch(BurstSearch&& other)
    : m_edges(std::move(other.m_edges)), m_fft_rank(std::move(other.m_fft_rank)), m_fft_coarse(std::move(other.m_fft_coarse)),
      m_fft_fine(std::move(other.m_fft_fine)), m_band_weights(std::move(other.m_band_weights)), m_mf(std::move(other.m_mf)),
      m_pre_conj(std::move(other.m_pre_conj)), m_spec_a(std::move(other.m_spec_a)), m_spec_b(std::move(other.m_spec_b)),
      m_seg(std::move(other.m_seg)), m_rot(std::move(other.m_rot)), m_mfo(std::move(other.m_mfo)), m_row(std::move(other.m_row)),
      m_row_out(std::move(other.m_row_out)), m_maps(std::move(other.m_maps)), m_edge_list(std::move(other.m_edge_list)) {}

ErrorOr<BurstSearch> BurstSearch::create(int32_t max_z) {
    auto edges = PowerEdges::create(max_z);
    if (edges.is_error())
        return edges.error().reword(String::from_literal("BurstSearch: power edges"));
    auto fft_rank = TRY(Fft::create(SEARCH_NPSD));
    auto fft_coarse = TRY(Fft::create(SEARCH_NFFT));
    auto fft_fine = TRY(Fft::create(SEARCH_FINE_BINS));
    auto band = TRY(Buffer<float>::create(SEARCH_HYPS * SEARCH_NPSD));
    auto mf = TRY(Buffer<float>::create(SEARCH_MF_TAPS));
    auto pre_conj = TRY(Buffer<Cf>::create(PREAMBLE_LEN));
    auto spec_a = TRY(Buffer<Cf>::create(SEARCH_NPSD));
    auto spec_b = TRY(Buffer<Cf>::create(SEARCH_NPSD));
    auto seg = TRY(Buffer<Cf>::create(2048));
    auto rot = TRY(Buffer<Cf>::create(2048));
    auto mfo = TRY(Buffer<Cf>::create(MF_COUNT_COARSE + 64));
    auto row = TRY(Buffer<Cf>::create(PREAMBLE_LEN));
    auto row_out = TRY(Buffer<Cf>::create(SEARCH_FINE_BINS));
    auto maps = TRY(Buffer<float>::create(SEARCH_MAX_CELLS * MAP_STRIDE));
    auto edge_list = TRY(Buffer<int64_t>::create(max_z / 100 + 8));
    // matched filter: the plain RRC at 8 samples per symbol (rx_v1_search._H_MF = F._rrc(8): no Kaiser window)
    TRY(rrc_taps(RRC_ALPHA, 8, RRC_SPAN, 0.0, mf.span()));
    // conj(PREAMBLE)
    {
        TRY(frank(8, pre_conj.span()));
        for (int32_t k = 0; k < PREAMBLE_LEN; k++)
            pre_conj[k] = std::conj(pre_conj[k]);
    }
    // band weights (rx_v1_search._band_weights): |fft(h exp(2 pi j hyp (n - 64) / FSD), 2048)|^2 / sum, in double
    {
        const double pi = 3.14159265358979323846;
        double wcos[SEARCH_NPSD], wsin[SEARCH_NPSD];
        for (int32_t k = 0; k < SEARCH_NPSD; k++) {
            wcos[k] = std::cos(2.0 * pi * k / SEARCH_NPSD);
            wsin[k] = -std::sin(2.0 * pi * k / SEARCH_NPSD);   // exp(-2 pi j k / N)
        }
        for (int32_t h = 0; h < SEARCH_HYPS; h++) {
            double ur[SEARCH_MF_TAPS], ui[SEARCH_MF_TAPS];
            for (int32_t n = 0; n < SEARCH_MF_TAPS; n++) {
                const double ang = 2.0 * pi * SEARCH_HYPOTHESES_HZ[h] * (n - L) / 56600.0;
                ur[n] = static_cast<double>(mf[n]) * std::cos(ang);
                ui[n] = static_cast<double>(mf[n]) * std::sin(ang);
            }
            double total = 0.0;
            double g[SEARCH_NPSD];
            for (int32_t bin = 0; bin < SEARCH_NPSD; bin++) {
                double re = 0.0, im = 0.0;
                for (int32_t n = 0; n < SEARCH_MF_TAPS; n++) {
                    const int32_t k = (n * bin) % SEARCH_NPSD;
                    re += ur[n] * wcos[k] - ui[n] * wsin[k];
                    im += ur[n] * wsin[k] + ui[n] * wcos[k];
                }
                g[bin] = re * re + im * im;
                total += g[bin];
            }
            for (int32_t bin = 0; bin < SEARCH_NPSD; bin++)
                band[h * SEARCH_NPSD + bin] = static_cast<float>(g[bin] / total);
        }
    }
    return BurstSearch(edges.release_value(), std::move(fft_rank), std::move(fft_coarse), std::move(fft_fine), std::move(band), std::move(mf),
                       std::move(pre_conj), std::move(spec_a), std::move(spec_b), std::move(seg), std::move(rot), std::move(mfo),
                       std::move(row), std::move(row_out), std::move(maps), std::move(edge_list));
}

// ---------------------------------------------------------------- ranking
bool BurstSearch::rank_hypotheses(Span<const Cf> z, int64_t z0, int64_t e, Ranking& result) {
    const int64_t ei = e - z0;
    int64_t a = ei - SEARCH_RANK_BEFORE;
    if (a < 0)
        a = 0;
    int64_t b = ei + SEARCH_RANK_AFTER;
    if (b > z.size())
        b = z.size();
    if (ei - a < SEARCH_RANK_BEFORE / 4 || b - ei < SEARCH_RANK_AFTER / 4)
        return false;
    const int32_t len_a = static_cast<int32_t>(b - ei), len_b = static_cast<int32_t>(ei - a);
    m_fft_rank.forward_zero_padded(Span<const Cf>(z.data() + ei, len_a), m_spec_a.span());
    m_fft_rank.forward_zero_padded(Span<const Cf>(z.data() + a, len_b), m_spec_b.span());
    double pa[SEARCH_HYPS];
    double pb[SEARCH_HYPS];
    for (int32_t h = 0; h < SEARCH_HYPS; h++) {
        const Span<const float> w = m_band_weights.const_span().slice(h * SEARCH_NPSD, SEARCH_NPSD);
        double sa = 0.0, sb = 0.0;
        for (int32_t k = 0; k < SEARCH_NPSD; k++) {
            sa += static_cast<double>(w[k]) * static_cast<double>(std::norm(m_spec_a[k]));
            sb += static_cast<double>(w[k]) * static_cast<double>(std::norm(m_spec_b[k]));
        }
        pa[h] = sa / len_a;
        pb[h] = sb / len_b;
        result.score[h] = pa[h] / (pb[h] > 1e-30 ? pb[h] : 1e-30);
    }
    // np.argsort(-score, kind="stable"): insertion sort, ties keep the lower index first
    for (int32_t h = 0; h < SEARCH_HYPS; h++) {
        int32_t j = h;
        while (j > 0 && result.score[result.order[j - 1]] < result.score[h]) {
            result.order[j] = result.order[j - 1];
            j--;
        }
        result.order[j] = h;
    }
    int32_t band = 0;   // np.argmax(pa): first maximum
    for (int32_t h = 1; h < SEARCH_HYPS; h++)
        if (pa[h] > pa[band])
            band = h;
    result.band = band;
    return true;
}

// ---------------------------------------------------------------- derotation and matched filter
void BurstSearch::rotator(Span<Cf> out, int32_t f_hz, int64_t m0) {
    const double pi = 3.14159265358979323846;
    const double w = -2.0 * pi * static_cast<double>(f_hz) / static_cast<double>(FSD_INT);
    const double step_re = std::cos(w), step_im = std::sin(w);
    for (int64_t b0 = 0; b0 < out.size(); b0 += SEARCH_ROT_BLOCK) {
        const int64_t start = m0 + b0;
        const int64_t phase = floor_mod(static_cast<int64_t>(f_hz) * start, FSD_INT);
        const double ang = -2.0 * pi * static_cast<double>(phase) / static_cast<double>(FSD_INT);
        const double ar = std::cos(ang), ai = std::sin(ang);
        double cr = 1.0, ci = 0.0;
        const int64_t end = b0 + SEARCH_ROT_BLOCK < out.size() ? b0 + SEARCH_ROT_BLOCK : out.size();
        for (int64_t k = b0; k < end; k++) {
            out[k] = Cf(static_cast<float>(ar * cr - ai * ci), static_cast<float>(ar * ci + ai * cr));
            const double nr = cr * step_re - ci * step_im;
            ci = cr * step_im + ci * step_re;
            cr = nr;
        }
    }
}

void BurstSearch::derotate(Span<const Cf> z, int64_t z0, int32_t f_hz, int64_t lo, int64_t hi) {
    const int64_t n = hi - lo;
    rotator(m_rot.span().slice(0, n), f_hz, lo);
    for (int64_t i = 0; i < n; i++) {
        const Cf v = z[lo - z0 + i];
        const Cf r = m_rot[i];
        m_seg[i] = Cf(v.real() * r.real() - v.imag() * r.imag(), v.real() * r.imag() + v.imag() * r.real());
    }
}

bool BurstSearch::mf_grid(Span<const Cf> z, int64_t z0, int32_t f_hz, int64_t start, int32_t count, int32_t step, Span<Cf> out) {
    const int64_t lo = start - L, hi = start + static_cast<int64_t>(step) * (count - 1) + L + 1;
    if (lo < z0 || hi > z0 + z.size())
        return false;
    if (hi - lo > m_seg.size() || out.size() < count)
        fatal("mf_grid: scratch too small");
    derotate(z, z0, f_hz, lo, hi);
    idle_fir(m_mf.const_span().slice(0, SEARCH_MF_TAPS), m_seg.const_span().slice(0, hi - lo), step, out.slice(0, count));   // the scalar loop of before, behind the kernel boundary (idle_kernel.h)
    return true;
}

// ---------------------------------------------------------------- coarse map, fine cell, cells
bool BurstSearch::coarse(Span<const Cf> z, int64_t z0, int64_t c, int32_t f_hz, Span<float> row_peaks) {
    if (row_peaks.size() != SEARCH_COARSE_POSITIONS)
        fatal("coarse: row_peaks needs 481 values");
    const int64_t start = c - SEARCH_SYMBOLS * SEARCH_SPSD;
    if (!mf_grid(z, z0, f_hz, start, MF_COUNT_COARSE, 2, m_mfo.span()))
        return false;
    for (int32_t pos = 0; pos < SEARCH_COARSE_POSITIONS; pos++) {
        float energy = 0.0f;
        for (int32_t k = 0; k < PREAMBLE_LEN; k++) {
            const Cf m = m_mfo[pos + 4 * k];
            energy += m.real() * m.real() + m.imag() * m.imag();
            const Cf p = m_pre_conj[k];
            m_row[k] = Cf(m.real() * p.real() - m.imag() * p.imag(), m.real() * p.imag() + m.imag() * p.real());
        }
        m_fft_coarse.forward_zero_padded(m_row.const_span(), m_row_out.span().slice(0, SEARCH_NFFT));
        float peak = 0.0f;
        for (int32_t b = 0; b < SEARCH_NFFT; b++) {
            const float v = std::norm(m_row_out[b]);
            if (v > peak)
                peak = v;
        }
        row_peaks[pos] = peak / (PREAMBLE_LEN * (energy > 1e-30f ? energy : 1e-30f));
    }
    return true;
}

void BurstSearch::fine(Span<const Cf> z, int64_t z0, int64_t n, int32_t f_hz, int64_t& index, double& cfo_hz, double& rho) {
    const int64_t lo = n - 1 - L, hi = n + 1 + static_cast<int64_t>(SEARCH_SPSD) * (PREAMBLE_LEN - 1) + L + 1;
    derotate(z, z0, f_hz, lo, hi);
    float best = -1.0f;
    int32_t best_i = 0, best_b = 0;
    for (int32_t i = 0; i < 3; i++) {
        float energy = 0.0f;
        for (int32_t k = 0; k < PREAMBLE_LEN; k++) {
            const int64_t idx = n - 1 + i + static_cast<int64_t>(SEARCH_SPSD) * k;   // decimated index of the matched filter output
            const Span<const Cf> s = m_seg.const_span().slice(idx - L - lo, SEARCH_MF_TAPS);
            float re = 0.0f, im = 0.0f;
            for (int32_t u = 0; u < SEARCH_MF_TAPS; u++) {
                re += m_mf[u] * s[u].real();
                im += m_mf[u] * s[u].imag();
            }
            energy += re * re + im * im;
            const Cf p = m_pre_conj[k];
            m_row[k] = Cf(re * p.real() - im * p.imag(), re * p.imag() + im * p.real());
        }
        m_fft_fine.forward_zero_padded(m_row.const_span(), m_row_out.span());
        const float norm = PREAMBLE_LEN * (energy > 1e-30f ? energy : 1e-30f);
        for (int32_t b = 0; b < SEARCH_FINE_BINS; b++) {
            const float v = std::norm(m_row_out[b]) / norm;
            if (v > best) {   // np.argmax over the (3, 1024) array: first maximum, row-major
                best = v;
                best_i = i;
                best_b = b;
            }
        }
    }
    index = n - 1 + best_i;
    const int32_t shifted = best_b < SEARCH_FINE_BINS / 2 ? best_b : best_b - SEARCH_FINE_BINS;   // np.fft.fftfreq order
    cfo_hz = static_cast<double>(f_hz) + static_cast<double>(shifted) * BASE_RATE / SEARCH_FINE_BINS;
    rho = static_cast<double>(best);
}

int32_t BurstSearch::cells(Span<const Cf> z, int64_t z0, int32_t f_hz, int64_t c, Span<const float> row_peaks, Span<SearchCell> out) {
    float peak[SEARCH_COARSE_POSITIONS];
    for (int32_t i = 0; i < SEARCH_COARSE_POSITIONS; i++)
        peak[i] = row_peaks[i];
    const int64_t start = c - SEARCH_SYMBOLS * SEARCH_SPSD;
    int32_t n = 0;
    for (int32_t iter = 0; iter < SEARCH_MAX_CELLS; iter++) {
        int32_t i = 0;
        for (int32_t j = 1; j < SEARCH_COARSE_POSITIONS; j++)
            if (peak[j] > peak[i])
                i = j;
        if (peak[i] <= 0.0f || (n > 0 && static_cast<double>(peak[i]) < SEARCH_CELL_KEEP * out[0].rho))
            break;
        const int64_t pos = start + 2 * static_cast<int64_t>(i);
        if (pos - 1 - L < z0 || pos + 1 + static_cast<int64_t>(SEARCH_SPSD) * (PREAMBLE_LEN - 1) + L + 1 > z0 + z.size()) {
            peak[i] = 0.0f;
            continue;
        }
        int64_t nd;
        double cfo, rho;
        fine(z, z0, pos, f_hz, nd, cfo, rho);
        out[n].n0 = 4 * nd;
        out[n].cfo_hz = cfo;
        out[n].rho = rho;
        n++;
        const int32_t lo = i - 3 > 0 ? i - 3 : 0, hi = i + 4 < SEARCH_COARSE_POSITIONS ? i + 4 : SEARCH_COARSE_POSITIONS;
        for (int32_t j = lo; j < hi; j++)
            peak[j] = 0.0f;
    }
    if (n == 0)
        return 0;
    // cells.sort(key=-rho): stable insertion sort, then the 0.6 rule and the first three
    for (int32_t i = 1; i < n; i++) {
        const SearchCell cur = out[i];
        int32_t j = i;
        while (j > 0 && out[j - 1].rho < cur.rho) {
            out[j] = out[j - 1];
            j--;
        }
        out[j] = cur;
    }
    int32_t kept = 0;
    for (int32_t i = 0; i < n && kept < SEARCH_MAX_CELLS; i++)
        if (out[i].rho >= SEARCH_CELL_KEEP * out[0].rho)
            out[kept++] = out[i];
    return kept;
}

// ---------------------------------------------------------------- one edge, the candidate list
int32_t BurstSearch::hypotheses(const Ranking& rk, Span<int32_t> hyps) {
    // the dedupe of dict.fromkeys(order[:2] + [band]) of rx_v1_search.search_edge
    if (hyps.size() < 3)
        fatal("BurstSearch::hypotheses: output span smaller than 3");
    int32_t n = 0;
    const int32_t wanted[3] = {rk.order[0], rk.order[1], rk.band};
    for (int32_t i = 0; i < 3; i++) {
        bool seen = false;
        for (int32_t j = 0; j < n; j++)
            if (hyps[j] == wanted[i])
                seen = true;
        if (!seen)
            hyps[n++] = wanted[i];
    }
    return n;
}

ErrorOr<bool> BurstSearch::search_edge(Span<const Cf> z, int64_t z0, int64_t edge, Span<SearchCell> cells_out, int32_t& n_cells) {
    n_cells = 0;
    if (edge % 4 != 0)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("search_edge: edge %lld is not a multiple of 4", static_cast<long long>(edge))};
    Ranking rk;
    if (!rank_hypotheses(z, z0, edge / 4, rk))
        return false;
    return search_ranked(z, z0, edge, rk, cells_out, n_cells);
}

ErrorOr<bool> BurstSearch::search_ranked(Span<const Cf> z, int64_t z0, int64_t edge, const Ranking& rk, Span<SearchCell> cells_out, int32_t& n_cells) {
    n_cells = 0;
    if (edge % 4 != 0)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("search_ranked: edge %lld is not a multiple of 4", static_cast<long long>(edge))};
    const int64_t c = (edge + 256) / 4;   // int(round((edge + RRC_DELAY) / D)), exact for edge % 4 == 0
    int32_t hyps[3];
    const int32_t n_h = hypotheses(rk, Span<int32_t>(hyps, 3));
    int32_t n_maps = 0;
    int32_t map_hyp[SEARCH_MAX_CELLS];
    int32_t best = -1;
    for (int32_t i = 0; i < n_h; i++) {
        const Span<float> map = m_maps.span().slice(n_maps * MAP_STRIDE, MAP_STRIDE);
        if (!coarse(z, z0, c, static_cast<int32_t>(SEARCH_HYPOTHESES_HZ[hyps[i]]), map.slice(0, SEARCH_COARSE_POSITIONS)))
            continue;
        float peak = 0.0f;
        for (int32_t j = 0; j < SEARCH_COARSE_POSITIONS; j++)
            if (map[j] > peak)
                peak = map[j];
        map[SEARCH_COARSE_POSITIONS] = peak;
        map_hyp[n_maps] = hyps[i];
        if (best < 0 || peak > m_maps[best * MAP_STRIDE + SEARCH_COARSE_POSITIONS])
            best = n_maps;
        n_maps++;
    }
    if (best < 0)
        return false;
    const float best_peak = m_maps[best * MAP_STRIDE + SEARCH_COARSE_POSITIONS];
    bool have = false;
    for (int32_t m = 0; m < n_maps; m++) {
        const Span<const float> map = m_maps.const_span().slice(m * MAP_STRIDE, MAP_STRIDE);
        if (static_cast<double>(map[SEARCH_COARSE_POSITIONS]) < SEARCH_FINE_RATIO * static_cast<double>(best_peak))
            continue;
        SearchCell found[SEARCH_MAX_CELLS];
        const int32_t k = cells(z, z0, static_cast<int32_t>(SEARCH_HYPOTHESES_HZ[map_hyp[m]]), c, map.slice(0, SEARCH_COARSE_POSITIONS), Span<SearchCell>(found, SEARCH_MAX_CELLS));
        if (k > 0 && (!have || found[0].rho > cells_out[0].rho)) {
            for (int32_t j = 0; j < k; j++)
                cells_out[j] = found[j];
            n_cells = k;
            have = true;
        }
    }
    return true;
}

int32_t BurstSearch::merge_candidate(Span<SearchCandidate> list, int32_t count, const SearchCandidate& c) {
    if (count > 0) {
        const int64_t d = list[count - 1].cells[0].n0 - c.cells[0].n0;
        if ((d < 0 ? -d : d) < SEARCH_MERGE_DISTANCE) {
            if (list[count - 1].cells[0].rho >= c.cells[0].rho)
                return count;
            count--;
        }
    }
    list[count] = c;
    return count + 1;
}

ErrorOr<DetectResult> BurstSearch::detect(Span<const Cf> z, int64_t z0, Span<SearchCandidate> out) {
    auto edge_scan = TRY(m_edges.window_edges(z, z0, 8.0, 1.15, m_edge_list.span()));
    const int32_t n_edges = edge_scan.count;
    int32_t count = 0, candidates_dropped = 0;
    for (int32_t i = 0; i < n_edges; i++) {
        SearchCandidate cand;
        cand.edge = m_edge_list[i];
        auto found = TRY(search_edge(z, z0, cand.edge, cand.cell_span(), cand.n_cells));
        if (found && cand.n_cells > 0 && cand.cells[0].rho >= SEARCH_COH_THRESHOLD) {
            if (count >= out.size()) {
                candidates_dropped++;
                continue;
            }
            count = merge_candidate(out, count, cand);
        }
    }
    return DetectResult{count, edge_scan.dropped, candidates_dropped};
}

}  // namespace modem
