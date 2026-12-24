// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "rx/demodulator.h"

#include <cmath>
#include <cstring>
#include <limits>
#include <utility>

#include "base/check.h"
#include "base/frame_geometry.h"
#include "base/stage_timing.h"
#include "fec/bit_packing.h"
#include "frame/header_block.h"
#include "frame/payload.h"
#include "rx/equalizer.h"
#include "rx/search.h"
#include "tx/mapper.h"
#include "tx/pilots.h"
#include "tx/pulse.h"
#include "tx/sequences.h"

namespace modem {

typedef std::complex<float> Cf;
typedef std::complex<double> Cd;

namespace {

const double PI = 3.14159265358979323846;
const double NO_MARGIN = 1e9;
const int32_t HEADER_BLOCK = HEADER_SYMBOLS_WITH_PILOTS;   // 196
const int32_t HEADER_ROWS = SYNC_HEADER_TOTAL;             // 260 = preamble + header block
const int32_t HEADER_PILOTS = REFINE_HEADER_PILOTS;        // 14
// Constant geometry (task 0087 A.4, audit row 23 and its ABOVE_CAPACITY sibling): no received value enters, the constants alone decide
static_assert(pilot_block_length(HEADER_SYMBOLS, PILOT_SPACING) == HEADER_BLOCK, "the header block is pilot_block_length(HEADER_SYMBOLS, PILOT_SPACING) symbols");
static_assert(count_pilot_positions(HEADER_BLOCK, HEADER_SYMBOLS, PILOT_SPACING) == HEADER_PILOTS, "the header block has HEADER_PILOTS pilot positions");
const int32_t HEADER_MF_TAPS_HALF = RRC_TAPS[2] / 2;       // 256
const int32_t HEADER_REACH = (RX_NT_HDR / 2) * (BASE_SPS / 2) + 6;   // regressor reach around a position: 64 + Lagrange 2 + slack
const int32_t HEADER_MF_MAX = (HEADER_ROWS - 1) * BASE_SPS + 2 * HEADER_REACH + 4;   // matched-filter outputs of the header stage

double db(double x) { return (x > 0.0 && std::isfinite(x)) ? 10.0 * std::log10(x) : std::numeric_limits<double>::quiet_NaN(); }

double relative_gap(double a, double b) {
    const double m = std::fmax(std::fabs(a), std::fabs(b));
    return m > 0.0 ? std::fabs(a - b) / m : 0.0;
}

// rx_v1._sinr(z, s): signal to error power after a gain fit g = <s, z> / <s, s>
double sinr_of(Span<const Cf> z, Span<const Cf> s) {
    const ptrdiff_t n = z.size();
    double num_re = 0.0, num_im = 0.0, den = 0.0, es = 0.0;
    for (ptrdiff_t i = 0; i < n; i++) {
        const double zr = z[i].real(), zi = z[i].imag(), sr = s[i].real(), si = s[i].imag();
        num_re += sr * zr + si * zi;   // conj(s) z
        num_im += sr * zi - si * zr;
        den += sr * sr + si * si;
        es += sr * sr + si * si;
    }
    const double gr = num_re / den, gi = num_im / den;
    double err = 0.0;
    for (ptrdiff_t i = 0; i < n; i++) {
        const double er = z[i].real() - (gr * s[i].real() - gi * s[i].imag());
        const double ei = z[i].imag() - (gr * s[i].imag() + gi * s[i].real());
        err += er * er + ei * ei;
    }
    return db((gr * gr + gi * gi) * (es / static_cast<double>(n)) / (err / static_cast<double>(n)));
}

// Carves typed regions out of one arena; base == nullptr only measures (every region 64-byte aligned).
struct Carver {
    Span<uint8_t> base;   // empty: only measure
    ptrdiff_t used;
    Span<uint8_t> take(ptrdiff_t bytes) {
        const Span<uint8_t> region = base.is_empty() ? Span<uint8_t>() : base.slice(used, bytes);
        used += (bytes + 63) / 64 * 64;
        return region;
    }
    // the typed views are made from the raw bytes of the region (the arena is 64-byte aligned, every region starts on a multiple of 64)
    Span<Cf> cf(ptrdiff_t n) { return Span<Cf>(reinterpret_cast<Cf*>(take(n * static_cast<ptrdiff_t>(sizeof(Cf))).data()), n); }
    Span<float> f32(ptrdiff_t n) { return Span<float>(reinterpret_cast<float*>(take(n * 4).data()), n); }
    Span<double> f64(ptrdiff_t n) { return Span<double>(reinterpret_cast<double*>(take(n * 8).data()), n); }
    Span<int32_t> i32(ptrdiff_t n) { return Span<int32_t>(reinterpret_cast<int32_t*>(take(n * 4).data()), n); }
    Span<Cd> cd(ptrdiff_t n) { return Span<Cd>(reinterpret_cast<Cd*>(take(n * static_cast<ptrdiff_t>(sizeof(Cd))).data()), n); }
    Span<uint8_t> u8(ptrdiff_t n) { return take(n); }
};

// The frame bound of the payload block: the most symbols (data and pilots) and pilots of a payload of MAX_USER_BYTES in any mode.
ErrorOr<void> frame_bounds(int32_t& max_block, int32_t& max_pilots) {
    auto length = TRY(payload_length(MAX_USER_BYTES));
    max_block = 0;
    max_pilots = 0;
    for (int32_t mode = 0; mode < N_MODES; mode++) {
        auto layout = TRY(payload_layout(length, mode));
        const int32_t block = pilot_block_length(layout.n_data, PILOT_SPACING);
        if (block > max_block)
            max_block = block;
        if (block - layout.n_data > max_pilots)
            max_pilots = block - layout.n_data;
    }
    return {};
}

// plain RRC at payload rate index k (frame_v1._rrc without the TX Kaiser window) and its fast-convolution filter; the taps exist only here
ErrorOr<MatchedFilter> make_matched_filter(int32_t k) {
    Buffer<float> t = TRY(Buffer<float>::create(RRC_TAPS[k]));
    TRY(rrc_taps(RRC_ALPHA, PAYLOAD_SPS[k], RRC_SPAN, 0.0, t.span()));
    return MatchedFilter::create(t.const_span(), DEMOD_MF_FFT[k]);
}

}  // namespace

const char* status_name(DemodStatus status) {
    switch (status) {
        case DemodStatus::NO_HEADER:
            return "NO_HEADER";
        case DemodStatus::HEADER_FAILED:
            return "HEADER_FAILED";
        case DemodStatus::HEADER_ONLY:
            return "HEADER_ONLY";
        case DemodStatus::PAYLOAD_TRUNCATED:
            return "PAYLOAD_TRUNCATED";
        case DemodStatus::PAYLOAD_TOO_LONG:
            return "PAYLOAD_TOO_LONG";
        case DemodStatus::PAYLOAD_BAD_FIELDS:
            return "PAYLOAD_BAD_FIELDS";
        case DemodStatus::PAYLOAD_DECODED:
            return "PAYLOAD_DECODED";
        case DemodStatus::HEADER_EQ_NOT_TRAINABLE:
            return "HEADER_EQ_NOT_TRAINABLE";
        case DemodStatus::HEADER_POSITIONS_OUTSIDE:
            return "HEADER_POSITIONS_OUTSIDE";
        case DemodStatus::PAYLOAD_EQ_NOT_TRAINABLE:
            return "PAYLOAD_EQ_NOT_TRAINABLE";
        case DemodStatus::PAYLOAD_CLOCK_NOT_ESTIMABLE:
            return "PAYLOAD_CLOCK_NOT_ESTIMABLE";
        case DemodStatus::PAYLOAD_POSITIONS_OUTSIDE:
            return "PAYLOAD_POSITIONS_OUTSIDE";
    }
    fatal("status_name: value outside the enum");
}

bool status_succeeded(DemodStatus status) {
    switch (status) {
        case DemodStatus::HEADER_ONLY:
        case DemodStatus::PAYLOAD_DECODED:
            return true;
        case DemodStatus::NO_HEADER:
        case DemodStatus::HEADER_FAILED:
        case DemodStatus::PAYLOAD_TRUNCATED:
        case DemodStatus::PAYLOAD_TOO_LONG:
        case DemodStatus::PAYLOAD_BAD_FIELDS:
        case DemodStatus::HEADER_EQ_NOT_TRAINABLE:
        case DemodStatus::HEADER_POSITIONS_OUTSIDE:
        case DemodStatus::PAYLOAD_EQ_NOT_TRAINABLE:
        case DemodStatus::PAYLOAD_CLOCK_NOT_ESTIMABLE:
        case DemodStatus::PAYLOAD_POSITIONS_OUTSIDE:
            return false;
    }
    fatal("status_succeeded: value outside the enum");
}

// Q-c, Q-d (task 0087 A.2): impossible by construction, see the header
void require_pilot_room(int32_t npil, int32_t max_pilots) {
    if (npil >= max_pilots)
        fatal("payload stage: more pilot positions than the instance holds");
}

void require_pilot_count(int32_t block, int32_t n_data, int32_t npil) {
    if (npil != block - n_data)
        fatal("payload stage: pilot count differs from block - n_data");
}

void require_short_segment(int32_t npil, int32_t length) {
    if (npil < RX_SFO_MIN_PILOTS && length > DEMOD_SHORT_SAMPLES)
        fatal("payload stage: short-burst segment above the short buffer");
}

PayloadSegment payload_segment(double p0, int32_t n_symbols, int32_t sps) {
    return PayloadSegment{static_cast<int64_t>(p0) - RX_PAD, static_cast<int64_t>(p0 + static_cast<double>(n_symbols * sps) * (1.0 + 1e-4)) + RX_PAD};
}

int64_t payload_read_end(double p0, int32_t n_symbols, int32_t sps) { return payload_segment(p0, n_symbols, sps).hi; }

int64_t burst_read_end(const BurstResult& r) {
    const int64_t header = static_cast<int64_t>(HEADER_ROWS) * BASE_SPS;
    const int64_t end = payload_read_end(r.start_f + static_cast<double>(header), static_cast<int32_t>(r.burst_samples - header), 1);
    const int64_t header_end = r.start + r.burst_samples + RX_PAD;
    return end > header_end ? end : header_end;
}

// ---------------------------------------------------------------- construction

Demodulator::Demodulator(Parts&& parts, Buffer<uint8_t>&& arena, const Regions& regions, int32_t max_samples, int32_t max_block, int32_t max_pilots, int64_t memory)
    : m_refiner(std::move(parts.refiner)), m_header_decoder(std::move(parts.header_decoder)), m_payload_decoder(std::move(parts.payload_decoder)),
      m_tracker(std::move(parts.tracker)), m_v3b(std::move(parts.v3b)), m_grid(std::move(parts.grid)), m_encoder(std::move(parts.encoder)),
      m_mf8(std::move(parts.mf8)), m_mf16(std::move(parts.mf16)), m_mf32(std::move(parts.mf32)), m_arena(std::move(arena)), m_max_samples(max_samples), m_max_block(max_block), m_max_pilots(max_pilots), m_diagnostics(false), m_v3b_on(RX_EQ_V3B_DEFAULT), m_dc_fit_on(RX_DC_FIT_DEFAULT), m_dc_c(0.0, 0.0), m_dc_w(0.0), m_memory(memory),
      m_diag{NO_MARGIN, NO_MARGIN, NO_MARGIN, NO_MARGIN, NO_MARGIN, NO_MARGIN, NO_MARGIN, NO_MARGIN, NO_MARGIN, NO_MARGIN}, m_round_global_margin(NO_MARGIN), m_round_ramp_margin(NO_MARGIN), m_round_tap_margin(NO_MARGIN), m_pay_n(0), m_user_n(0), m_r(regions) {}

Demodulator::Demodulator(Demodulator&& other)
    : m_refiner(std::move(other.m_refiner)), m_header_decoder(std::move(other.m_header_decoder)), m_payload_decoder(std::move(other.m_payload_decoder)),
      m_tracker(std::move(other.m_tracker)), m_v3b(std::move(other.m_v3b)), m_grid(std::move(other.m_grid)), m_encoder(std::move(other.m_encoder)),
      m_mf8(std::move(other.m_mf8)), m_mf16(std::move(other.m_mf16)), m_mf32(std::move(other.m_mf32)), m_arena(std::move(other.m_arena)), m_max_samples(other.m_max_samples), m_max_block(other.m_max_block), m_max_pilots(other.m_max_pilots),
      m_diagnostics(other.m_diagnostics), m_v3b_on(other.m_v3b_on), m_dc_fit_on(other.m_dc_fit_on), m_dc_c(other.m_dc_c), m_dc_w(other.m_dc_w), m_memory(other.m_memory), m_diag(other.m_diag), m_pay_n(other.m_pay_n), m_user_n(other.m_user_n),
      m_r(other.m_r) {}   // the views point into the arena, whose memory does not move

// The listing of all scratch regions: measures (base == nullptr) and binds. Contents are not touched.
ptrdiff_t Demodulator::carve(Regions& r, Span<uint8_t> base, int32_t max_block, int32_t max_pilots) {
    Carver c{base, 0};
    const ptrdiff_t block = max_block, pilots = max_pilots;
    r.mf_chunk = c.cf(DEMOD_MF_BLOCK_MAX);
    r.preamble = c.cf(PREAMBLE_LEN);
    r.hdr_ref = c.cf(HEADER_PILOTS);
    r.hdr_pil = c.i32(HEADER_PILOTS);
    r.hdr_mf = c.cf(HEADER_MF_MAX);
    r.hdr_R = c.cf(static_cast<ptrdiff_t>(HEADER_ROWS) * RX_NT_HDR);
    r.hdr_T = c.cf(static_cast<ptrdiff_t>(PREAMBLE_LEN + HEADER_PILOTS) * RX_NT_HDR);
    r.hdr_z = c.cf(HEADER_ROWS);
    r.hdr_gain = c.cf(HEADER_BLOCK);
    r.hdr_zpil = c.cf(HEADER_PILOTS);
    r.hdr_zt = c.cf(HEADER_BLOCK);
    r.hdr_b = c.cf(PREAMBLE_LEN + HEADER_PILOTS);
    r.hdr_nv = c.f32(HEADER_BLOCK);
    r.hdr_pos = c.f64(HEADER_ROWS);
    r.kept_zt = c.cf(HEADER_BLOCK);
    r.kept_nv = c.f32(HEADER_BLOCK);
    r.kept_bits = c.u8(HEADER_INFO_BITS);
    r.short_mf = c.cf(DEMOD_SHORT_SAMPLES);
    r.Rt = c.cf((TRAIN_LEN + pilots) * RX_NT_PAY);
    r.Rk = c.cf((TRAIN_LEN + pilots) * RX_NT_PAY);   // the known rows before the division by the first gain (V3b)
    r.Rblock = c.cf(static_cast<ptrdiff_t>(DEMOD_REG_BLOCK) * RX_NT_PAY);
    r.pay_z = c.cf(block);
    r.pay_gain = c.cf(block);
    r.pay_zt = c.cf(block);
    r.pay_nv = c.f32(block);
    r.zpil = c.cf(pilots);
    r.ref = c.cf(pilots);
    r.btrain = c.cf(TRAIN_LEN + pilots);
    r.known = c.cf(block);
    r.known_data = c.cf(block);
    r.pil = c.i32(pilots);
    r.pos_t = c.f64(TRAIN_LEN + pilots);
    r.dc_col = c.cd(TRAIN_LEN + pilots);   // task 0092 A (b): the DC regressor of the retraining rows
    r.pos_block = c.f64(DEMOD_REG_BLOCK);
    r.user = c.u8(MAX_USER_BYTES);
    r.coded = c.u8(2 * (8 * MAX_CW_BYTES + 6) + 16);
    return c.used;
}

ErrorOr<Demodulator> Demodulator::create(int32_t max_payload_samples) {
    if (max_payload_samples < 4096)
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::format("Demodulator: max_payload_samples %d below 4096", max_payload_samples)};
    int32_t frame_block = 0, frame_pilots = 0;
    TRY(frame_bounds(frame_block, frame_pilots));
    // the payload segment holds (TRAIN_LEN + block) symbols of at least PAYLOAD_SPS[0] samples plus 2 RX_PAD
    const int32_t cap_block = (max_payload_samples - 2 * RX_PAD) / PAYLOAD_SPS[0] + 1 - TRAIN_LEN;
    const int32_t max_block = frame_block < cap_block ? frame_block : cap_block;
    const int32_t cap_pilots = max_block / (PILOT_SPACING - 1) + 3;
    const int32_t max_pilots = frame_pilots < cap_pilots ? frame_pilots : cap_pilots;
    if (max_block < 64 || max_pilots < HEADER_PILOTS)
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::format("Demodulator: max_payload_samples %d too small", max_payload_samples)};
    auto refiner = Refiner::create();
    auto header_decoder = HeaderDecoder::create();
    auto payload_decoder = PayloadDecoder::create();
    auto tracker = PilotTracker::create(max_pilots);
    auto v3b = V3bEqualizer::create(max_pilots);
    auto grid = ClockGrid::create(max_payload_samples, max_pilots);
    auto encoder = CodewordEncoder::create(8 * MAX_CW_BYTES);
    if (refiner.is_error())
        return refiner.error().reword(String::from_literal("Demodulator: refiner"));
    if (header_decoder.is_error())
        return header_decoder.error().reword(String::from_literal("Demodulator: header decoder"));
    if (payload_decoder.is_error())
        return payload_decoder.error().reword(String::from_literal("Demodulator: payload decoder"));
    if (tracker.is_error())
        return tracker.error().reword(String::from_literal("Demodulator: pilot tracker"));
    if (v3b.is_error())
        return v3b.error().reword(String::from_literal("Demodulator: V3b equaliser"));
    if (grid.is_error())
        return grid.error().reword(String::from_literal("Demodulator: clock grid"));
    if (encoder.is_error())
        return encoder.error().reword(String::from_literal("Demodulator: codeword encoder"));
    auto mf8 = make_matched_filter(0);
    auto mf16 = make_matched_filter(1);
    auto mf32 = make_matched_filter(2);
    if (mf8.is_error())
        return mf8.error().reword(String::format("Demodulator: matched filter at %d samples per symbol", static_cast<int>(PAYLOAD_SPS[0])));
    if (mf16.is_error())
        return mf16.error().reword(String::format("Demodulator: matched filter at %d samples per symbol", static_cast<int>(PAYLOAD_SPS[1])));
    if (mf32.is_error())
        return mf32.error().reword(String::format("Demodulator: matched filter at %d samples per symbol", static_cast<int>(PAYLOAD_SPS[2])));
    Regions measured;
    const ptrdiff_t bytes = carve(measured, Span<uint8_t>(), max_block, max_pilots);
    auto arena = Buffer<uint8_t>::create(bytes);
    if (arena.is_error())
        return arena.error().reword(String::from_literal("Demodulator: work arena"));
    Buffer<uint8_t> memory = arena.release_value();
    Regions r;
    carve(r, memory.span(), max_block, max_pilots);
    // constant tables
    TRY(frank(8, r.preamble));
    TRY(pilot_values(2, r.hdr_ref));
    // the header geometry is fixed by the constants (static_asserts at the top of this file: exactly HEADER_PILOTS pilot positions in HEADER_BLOCK), so
    // the loop fills hdr_pil[0..HEADER_PILOTS) completely and writes nothing else (task 0087 A.4: the run-time checks became static_asserts)
    int32_t n = 0;
    for (int32_t i = 0; i < HEADER_BLOCK; i++) {
        if (is_pilot_position(i, HEADER_SYMBOLS, PILOT_SPACING))
            r.hdr_pil[n++] = i;
    }
    for (int32_t i = 0; i < PREAMBLE_LEN; i++)
        r.hdr_b[i] = r.preamble[i];
    for (int32_t j = 0; j < HEADER_PILOTS; j++)
        r.hdr_b[PREAMBLE_LEN + j] = r.hdr_ref[j];
    // memory estimate: the arena, the matched-filter store of the ClockGrid and the per-pilot / per-row arrays of the tracker and the grid
    const int64_t grid_bytes = static_cast<int64_t>(max_payload_samples) * 8 + static_cast<int64_t>(TRAIN_LEN + max_pilots) * (RX_NT_PAY * 8 + 8 + 8) + static_cast<int64_t>(max_pilots) * 20;
    // (+ the shared work array of the ramp FFT of each of the two trackers, task 0076: the PFFFT setups are the size of the scalar tables of before)
    const int64_t tracker_bytes = static_cast<int64_t>(max_pilots) * (2 * 4 + 2 * 8 + 3 * 8 + 4 * 16 + 8 * 8 * 4) + 4 * 4096 * 8 + 2 * static_cast<int64_t>(tracker.value().ramp_fft_work_bytes());
    const int64_t v3b_bytes = v3b.value().memory_bytes();
    Parts parts{refiner.release_value(), header_decoder.release_value(), payload_decoder.release_value(), tracker.release_value(), v3b.release_value(), grid.release_value(),
                encoder.release_value(), mf8.release_value(), mf16.release_value(), mf32.release_value()};
    // the three MatchedFilter objects: per FFT size N the taps spectrum + window (2 x 8 N) and the Fft (twiddles 8 N, bit reversal 4 N, work + staging 2 x 8 N)
    int64_t mf_bytes = 0;
    for (int32_t k = 0; k < 3; k++)
        mf_bytes += 44LL * DEMOD_MF_FFT[k];
    return Demodulator(std::move(parts), std::move(memory), r, max_payload_samples, max_block, max_pilots, static_cast<int64_t>(bytes) + grid_bytes + tracker_bytes + mf_bytes + v3b_bytes);
}

// ---------------------------------------------------------------- matched filter

// Derotation by exp(-2 pi j cfo (index) / FS) (phase from the absolute index in double, anchored every 1024 samples, recursion inside) written as float32
// into the input window of the fast convolution, then one overlap-save block per DEMOD_MF_FFT[sps_index] - taps + 1 outputs:
// mf[i] = sum_k h[k] seg[i + half - k] with seg = 0 outside the window (fftconvolve "same"). count may span several blocks (header stage).
void Demodulator::matched_filter(Span<const Cf> y, int64_t y0, int64_t lo, int32_t length, double cfo_hz, int32_t sps_index, int32_t first, Span<Cf> out) {
    const int32_t count = static_cast<int32_t>(out.size());
    const NonNull<MatchedFilter> mf(mf_for(sps_index));
    const int32_t taps = mf->taps();
    const int32_t half = taps / 2;
    const int32_t block = mf->block_outputs();
    const double w = -2.0 * PI * cfo_hz / FS;
    const double sr = std::cos(w), si = std::sin(w);
    const Span<Cf> x = mf->input();
    for (int32_t b0 = 0; b0 < count; b0 += block) {
        const int32_t n = count - b0 < block ? count - b0 : block;
        const int64_t w0 = static_cast<int64_t>(first) + b0 - half;   // window index of x[0]
        const int32_t nx = n + 2 * half;                              // the samples the n outputs read
        for (int32_t j0 = 0; j0 < nx; j0 += 1024) {
            const double cycles = cfo_hz * static_cast<double>(lo + w0 + j0) / FS;
            const double ang = -2.0 * PI * (cycles - std::floor(cycles));
            double cr = std::cos(ang), ci = std::sin(ang);
            const int32_t j1 = j0 + 1024 < nx ? j0 + 1024 : nx;
            for (int32_t j = j0; j < j1; j++) {
                const int64_t wi = w0 + j;
                if (wi < 0 || wi >= length) {
                    x[j] = Cf(0.0f, 0.0f);
                } else {
                    const Cf v = y[lo - y0 + wi];
                    x[j] = Cf(static_cast<float>(v.real() * cr - v.imag() * ci), static_cast<float>(v.real() * ci + v.imag() * cr));
                }
                const double nr = cr * sr - ci * si;
                ci = cr * si + ci * sr;
                cr = nr;
            }
        }
        for (int32_t j = nx; j < mf->window(); j++)
            x[j] = Cf(0.0f, 0.0f);
        mf->run(out.slice(b0, n));
    }
}

// ---------------------------------------------------------------- equaliser helpers

ErrorOr<void> Demodulator::block_regressors(Span<const Cf> mf, double a, double step, int32_t sps, int32_t row0, int32_t r0, int32_t nb) {
    for (int32_t i = 0; i < nb; i++)
        m_r.pos_block[i] = a + step * static_cast<double>(row0 + r0 + i);
    const Span<Cf> rows = m_r.Rblock.slice(0, static_cast<ptrdiff_t>(nb) * RX_NT_PAY);
    TRY(eq_regressors(mf, m_r.pos_block.slice(0, nb), sps / 2, RX_NT_PAY, rows));
    dc_clean(rows, m_r.pos_block.slice(0, nb), sps / 2);
    return {};
}

// rx_v1.dc_clean_rows, the subtraction: row i, tap k -= c exp(-j w (pos_i + (k - p / 2) step)), with the DC c and w of the last retraining
// (nothing when its DC weight was 0). Phase in double from the position, as the Python expression.
void Demodulator::dc_clean(Span<Cf> rows, Span<const double> pos, int32_t step) const {
    if (m_dc_c == Cd(0.0, 0.0))
        return;
    const int32_t p = RX_NT_PAY;
    for (ptrdiff_t i = 0; i < pos.size(); i++) {
        for (int32_t k = 0; k < p; k++) {
            const double ph = -m_dc_w * (pos[i] + static_cast<double>((k - p / 2) * step));
            const Cd q = Cd(rows[i * p + k]) - m_dc_c * Cd(std::cos(ph), std::sin(ph));
            rows[i * p + k] = Cf(static_cast<float>(q.real()), static_cast<float>(q.imag()));
        }
    }
}

ErrorOr<void> Demodulator::equalise_rows(Span<const Cf> mf, double a, double step, int32_t sps, int32_t row0, Span<const Cd> w, Span<Cf> z) {
    const int32_t rows = static_cast<int32_t>(z.size());
    STAGE_BEGIN(m_timers, StageId::PAY_EQ_ROWS);
    for (int32_t r0 = 0; r0 < rows; r0 += DEMOD_REG_BLOCK) {
        const int32_t nb = rows - r0 < DEMOD_REG_BLOCK ? rows - r0 : DEMOD_REG_BLOCK;
        TRY(block_regressors(mf, a, step, sps, row0, r0, nb));
        eq_apply(m_r.Rblock.slice(0, static_cast<ptrdiff_t>(nb) * RX_NT_PAY), nb, RX_NT_PAY, w.slice(0, RX_NT_PAY), z.slice(r0, nb));
    }
    STAGE_END(m_timers);
    return {};
}

// rx_v1_eq.v3b_interp over the payload rows: the same regressor blocks as equalise_rows, applied with the interpolated V3b taps (row0 = TRAIN_LEN, so r0 is the payload row)
ErrorOr<void> Demodulator::equalise_rows_v3b(Span<const Cf> mf, double a, double step, int32_t sps, int32_t row0, Span<Cf> z) {
    const int32_t rows = static_cast<int32_t>(z.size());
    STAGE_BEGIN(m_timers, StageId::PAY_EQ_ROWS);
    for (int32_t r0 = 0; r0 < rows; r0 += DEMOD_REG_BLOCK) {
        const int32_t nb = rows - r0 < DEMOD_REG_BLOCK ? rows - r0 : DEMOD_REG_BLOCK;
        TRY(block_regressors(mf, a, step, sps, row0, r0, nb));
        m_v3b.apply(m_r.Rblock.slice(0, static_cast<ptrdiff_t>(nb) * RX_NT_PAY), r0, nb, z.slice(r0, nb));
    }
    STAGE_END(m_timers);
    return {};
}

// Diagnostics only: the half-window decision of the last payload tracking call (info() of the tracker); called after each of the two calls.
void Demodulator::note_half_margin() {
    const NonNull<const TrackInfo> info(m_tracker.info());
    double best = HUGE_VAL;
    for (int32_t i = 0; i < info->n_halves; i++)
        best = info->loo[i] < best ? info->loo[i] : best;
    if (info->n_halves > 1 && best > 0.0) {
        for (int32_t i = 0; i < info->n_halves; i++) {
            const double gap = relative_gap(info->loo[i], best * (1.0 + RX_ADAPT_TOL));
            if (gap < m_diag.half_margin)
                m_diag.half_margin = gap;
        }
    }
}

// Diagnostics only: the PRESS of every candidate tap count of the selection, the gap between the chosen one and the best other.
void Demodulator::note_tap_margin(Span<const Cf> matrix, int32_t rows, Span<const Cf> b, Span<const int32_t> counts, int32_t chosen, double& margin) {
    const Span<const int32_t> candidates = counts.is_empty() ? Span<const int32_t>(EQ_TAP_COUNTS, static_cast<ptrdiff_t>(EQ_TAP_COUNTS_COUNT)) : counts;
    double chosen_press = -1.0;
    double press[8];
    int32_t used[8];
    int32_t n = 0;
    for (ptrdiff_t k = 0; k < candidates.size() && n < 8; k++) {
        if (candidates[k] > RX_NT_PAY)
            continue;
        auto p = eq_press(matrix, rows, RX_NT_PAY, b, candidates[k], false);
        if (p.is_error() || !p.value().succeeded())
            continue;
        press[n] = p.value().press;
        used[n] = candidates[k];
        if (candidates[k] == chosen)
            chosen_press = p.value().press;
        n++;
    }
    if (chosen_press < 0.0)
        return;
    for (int32_t i = 0; i < n; i++) {
        if (used[i] == chosen)
            continue;
        const double gap = relative_gap(press[i], chosen_press);
        if (gap < margin)
            margin = gap;
    }
}

// ---------------------------------------------------------------- header stage

// rx_v1.header_stage(y, start_f, cfo)
ErrorOr<bool> Demodulator::header_stage(Span<const Cf> y, int64_t y0, double start_f, double cfo_hz, double& sinr_train_db, int32_t& taps, HeaderTrack& track,
                                        DemodStatus& stopped) {
    stopped = DemodStatus::NO_HEADER;
    const int64_t s = static_cast<int64_t>(start_f);
    const int64_t lo = s - RX_PAD;
    const int64_t hi = s + static_cast<int64_t>(HEADER_ROWS) * BASE_SPS + RX_PAD;
    if (lo < y0 || hi > y0 + y.size())
        return false;
    m_round_global_margin = m_round_ramp_margin = m_round_tap_margin = NO_MARGIN;
    const int32_t length = static_cast<int32_t>(hi - lo);
    const double a = start_f - static_cast<double>(lo);
    // the matched-filter outputs the regressors read: [floor(a) - reach, floor(a + 32 259) + reach]
    int64_t first = static_cast<int64_t>(std::floor(a)) - HEADER_REACH;
    int64_t last = static_cast<int64_t>(std::floor(a + static_cast<double>(BASE_SPS) * (HEADER_ROWS - 1))) + HEADER_REACH;
    if (first < 0)
        first = 0;
    if (last > length - 1)
        last = length - 1;
    const int32_t count = static_cast<int32_t>(last - first + 1);
    if (count > HEADER_MF_MAX)
        return Error{ErrorCode::ABOVE_CAPACITY, String::format("Demodulator: header matched-filter range %d above %d", count, HEADER_MF_MAX)};
    STAGE_BEGIN(m_timers, StageId::HDR_FRONT);
    matched_filter(y, y0, lo, length, cfo_hz, 2, static_cast<int32_t>(first), m_r.hdr_mf.slice(0, count));
    for (int32_t k = 0; k < HEADER_ROWS; k++)
        m_r.hdr_pos[k] = (a + static_cast<double>(BASE_SPS) * k) - static_cast<double>(first);   // positions(start_f - lo, 32, k), relative to the first output
    const int32_t stride = RX_NT_HDR;
    // Q-g (task 0086 A1): the positions derive from the refined start; outside the filtered range they are an outcome of the round, not an error
    if (!eq_positions_inside(count, m_r.hdr_pos, BASE_SPS / 2, stride)) {
        STAGE_END(m_timers);
        stopped = DemodStatus::HEADER_POSITIONS_OUTSIDE;
        return false;
    }
    Span<Cf> R = m_r.hdr_R;
    TRY(eq_regressors(m_r.hdr_mf.slice(0, count), m_r.hdr_pos, BASE_SPS / 2, stride, R));
    STAGE_END(m_timers);
    Cd w[RX_NT_HDR];
    STAGE_BEGIN(m_timers, StageId::HDR_EQ);
    auto sel = eq_train_select(R, PREAMBLE_LEN, stride, m_r.preamble, Span<const int32_t>(), false, Span<Cd>(w, stride));
    if (sel.is_error())
        return sel.error().reword(String::from_literal("header stage: first training"));
    if (!sel.value().succeeded()) {
        STAGE_END(m_timers);
        stopped = DemodStatus::HEADER_EQ_NOT_TRAINABLE;
        return false;
    }
    const double nv_train = sel.value().nv;
    if (m_diagnostics)
        note_tap_margin(R, PREAMBLE_LEN, m_r.preamble, Span<const int32_t>(), sel.value().taps, m_round_tap_margin);
    eq_apply(R, HEADER_ROWS, stride, Span<const Cd>(w, stride), m_r.hdr_z);
    STAGE_END(m_timers);
    Span<Cf> z = m_r.hdr_z.slice(PREAMBLE_LEN, HEADER_BLOCK);   // z[n0:]
    // second pass: the pilots, normalised by their static tracked gain, join the training
    STAGE_BEGIN(m_timers, StageId::HDR_TRACK);
    for (int32_t j = 0; j < HEADER_PILOTS; j++)
        m_r.hdr_zpil[j] = z[m_r.hdr_pil[j]];
    m_tracker.reset();
    m_tracker.clear_margins();
    auto tracked_first = m_tracker.advance(m_r.hdr_pil, m_r.hdr_zpil, m_r.hdr_ref);
    if (tracked_first.is_error())
        return tracked_first.error().reword(String::from_literal("header stage: first pilot tracking"));
    TRY(m_tracker.track_global(-(PREAMBLE_LEN + 1) / 2.0, static_cast<double>(PREAMBLE_LEN), HEADER_BLOCK, m_r.hdr_gain));
    STAGE_END(m_timers);
    STAGE_BEGIN(m_timers, StageId::HDR_EQ);
    for (int32_t i = 0; i < PREAMBLE_LEN * stride; i++)
        m_r.hdr_T[i] = R[i];
    for (int32_t j = 0; j < HEADER_PILOTS; j++) {
        const int32_t pos = m_r.hdr_pil[j];
        const Cd g(m_r.hdr_gain[pos]);
        for (int32_t c = 0; c < stride; c++) {
            const Cd v = Cd(R[static_cast<ptrdiff_t>(PREAMBLE_LEN + pos) * stride + c]) / g;
            m_r.hdr_T[static_cast<ptrdiff_t>(PREAMBLE_LEN + j) * stride + c] = Cf(static_cast<float>(v.real()), static_cast<float>(v.imag()));
        }
    }
    auto sel2 = eq_train_select(m_r.hdr_T, PREAMBLE_LEN + HEADER_PILOTS, stride, m_r.hdr_b, Span<const int32_t>(), false, Span<Cd>(w, stride));
    if (sel2.is_error())
        return sel2.error().reword(String::from_literal("header stage: second training (with the pilots)"));
    if (!sel2.value().succeeded()) {
        STAGE_END(m_timers);
        stopped = DemodStatus::HEADER_EQ_NOT_TRAINABLE;
        return false;
    }
    if (m_diagnostics)
        note_tap_margin(m_r.hdr_T, PREAMBLE_LEN + HEADER_PILOTS, m_r.hdr_b, Span<const int32_t>(), sel2.value().taps, m_round_tap_margin);
    taps = sel2.value().taps;
    eq_apply(R, HEADER_ROWS, stride, Span<const Cd>(w, stride), m_r.hdr_z);
    STAGE_END(m_timers);
    // gain and noise (tracked_offset is a no-op while OFFSET_LS is off)
    STAGE_BEGIN(m_timers, StageId::HDR_TRACK);
    for (int32_t j = 0; j < HEADER_PILOTS; j++)
        m_r.hdr_zpil[j] = z[m_r.hdr_pil[j]];
    m_tracker.reset();
    auto tracked_second = m_tracker.advance(m_r.hdr_pil, m_r.hdr_zpil, m_r.hdr_ref);
    if (tracked_second.is_error())
        return tracked_second.error().reword(String::from_literal("header stage: second pilot tracking"));
    track = TRY(m_tracker.header_track(nv_train, HEADER_BLOCK, m_r.hdr_gain));
    if (m_diagnostics) {
        m_round_global_margin = m_tracker.margins().global;
        m_round_ramp_margin = m_tracker.margins().ramp;
        const double gap = relative_gap(track.vl, RX_HDR_LOCAL_RATIO * track.vg);
        if (gap < m_diag.static_local_margin)
            m_diag.static_local_margin = gap;
    }
    track_normalise(z, m_r.hdr_gain, track.nv, m_r.hdr_zt, m_r.hdr_nv);
    STAGE_END(m_timers);
    sinr_train_db = db(1.0 / nv_train);
    return true;
}

// ---------------------------------------------------------------- payload stage

// rx_v1.payload_stage(y, rec, h, md) for the header of the kept candidate
ErrorOr<bool> Demodulator::payload_stage(Span<const Cf> y, int64_t y0, double start_f, double cfo_hz, int32_t sps_index, int32_t n_data, int32_t bits_per_symbol,
                                         BurstResult& out, DemodStatus& stopped) {
    const int32_t sps = PAYLOAD_SPS[sps_index];
    const int32_t block = pilot_block_length(n_data, PILOT_SPACING);
    const int32_t n = TRAIN_LEN + block;
    m_dc_c = Cd(0.0, 0.0);   // task 0092 A (b): no DC cleaning until the retraining chose the regressor
    const double p0 = start_f + static_cast<double>(HEADER_ROWS * BASE_SPS);   // first training symbol
    const PayloadSegment segment = payload_segment(p0, n, sps);
    const int64_t lo = segment.lo;
    const int64_t hi = segment.hi;
    if (lo < y0 || hi > y0 + y.size()) {
        stopped = DemodStatus::PAYLOAD_TRUNCATED;
        return false;
    }
    const int64_t length64 = hi - lo;
    if (length64 > m_max_samples) {
        stopped = DemodStatus::PAYLOAD_TOO_LONG;
        return false;
    }
    const int32_t length = static_cast<int32_t>(length64);
    const int32_t half = track_half_window(sps);
    // pilot positions in the block (pilot_mask) and their known values. Q-c (task 0087 A.2, impossible by construction: the block was bounded by m_max_block
    // in demodulate() and m_max_pilots is the pilot count of that bound): the room check comes before the write, then the count identity
    int32_t npil = 0;
    for (int32_t i = 0; i < block; i++) {
        if (is_pilot_position(i, n_data, PILOT_SPACING)) {
            require_pilot_room(npil, m_max_pilots);
            m_r.pil[npil++] = i;
        }
    }
    require_pilot_count(block, n_data, npil);
    // Q-d (impossible by construction: at most 16 922 samples (mode 2, length 78, rate 2) against DEMOD_SHORT_SAMPLES = 20 000, every mode, rate and length run through in demodulator.test.cpp)
    require_short_segment(npil, length);
    TRY(pilot_values(bits_per_symbol, m_r.ref.slice(0, npil)));
    // matched filter at the payload rate, block by block into the ClockGrid (advance) or the short buffer
    const bool skip = npil < RX_SFO_MIN_PILOTS;
    ClockGridBurst burst{p0 - static_cast<double>(lo), sps, half, bits_per_symbol, m_r.pil.slice(0, npil)};
    TRY(m_grid.begin(burst));
    const int32_t mf_block = mf_for(sps_index).block_outputs();
    for (int32_t b0 = 0; b0 < length; b0 += mf_block) {
        const int32_t nb = length - b0 < mf_block ? length - b0 : mf_block;
        STAGE_BEGIN(m_timers, StageId::PAY_MF);
        matched_filter(y, y0, lo, length, cfo_hz, sps_index, b0, m_r.mf_chunk.slice(0, nb));
        TRY(m_grid.advance(m_r.mf_chunk.slice(0, nb)));
        if (skip) {
            for (int32_t i = 0; i < nb; i++)
                m_r.short_mf[b0 + i] = m_r.mf_chunk[i];
        }
        STAGE_END(m_timers);
    }
    const Span<const Cf> mf = skip ? m_r.short_mf.slice(0, length) : m_grid.stream();
    // Q-g (task 0086 A1): the regressor positions of the clock grid derive from the header (p0, the pilots of the length): outside the stream = outcome
    if (!m_grid.positions_inside()) {
        stopped = DemodStatus::PAYLOAD_POSITIONS_OUTSIDE;
        return false;
    }
    // sample-clock offset (sample_clock: no search below RX_SFO_MIN_PILOTS pilots)
    STAGE_BEGIN(m_timers, StageId::GRID_REST);   // the entries inside ClockGrid (regressors, training, tracking, ramp FFT) are taken out of this one
    auto clock = m_grid.finish();
    STAGE_END(m_timers);
    if (clock.is_error())
        return clock.release_error();
    if (!clock.value().succeeded()) {
        stopped = DemodStatus::PAYLOAD_CLOCK_NOT_ESTIMABLE;
        return false;
    }
    if (m_diagnostics) {
        m_diag.clock_tap_margin = m_grid.margins().tap;
        m_diag.clock_ramp_margin = m_grid.margins().ramp;
    }
    const double eps = clock.value().ppm;
    out.sfo_ppm = eps;
    out.clock_best = clock.value().best;
    const Span<const double> costs = m_grid.costs();
    for (int32_t i = 0; i < CLOCK_GRID_POINTS; i++)
        out.clock_costs[i] = costs.size() == CLOCK_GRID_POINTS ? costs[i] : std::numeric_limits<double>::quiet_NaN();
    if (m_diagnostics && costs.size() == CLOCK_GRID_POINTS && clock.value().best >= 0) {
        double second = HUGE_VAL;
        for (int32_t i = 0; i < CLOCK_GRID_POINTS; i++) {
            if (i != clock.value().best && costs[i] < second)
                second = costs[i];
        }
        const double gap = relative_gap(costs[clock.value().best], second);
        if (gap < m_diag.clock_margin)
            m_diag.clock_margin = gap;
    }
    // equaliser: regressors of the training rows and the pilot rows at the corrected symbol spacing
    const double a = p0 - static_cast<double>(lo);
    const double step = static_cast<double>(sps) * (1.0 + eps * 1e-6);
    const int32_t stride = RX_NT_PAY;
    const int32_t rows_t = TRAIN_LEN + npil;
    // Q-g (task 0086 A1): every regressor row of this stage (training, pilots, data: rows 0 .. n - 1) lies between the first and the last row (step > 0,
    // the same expression as below and in equalise_rows, so the check is exact); the positions derive from the header and the clock estimate: an outcome
    const double extremes[2] = {a + step * static_cast<double>(0), a + step * static_cast<double>(n - 1)};
    if (!eq_positions_inside(mf.size(), Span<const double>(extremes, 2), sps / 2, stride)) {
        stopped = DemodStatus::PAYLOAD_POSITIONS_OUTSIDE;
        return false;
    }
    for (int32_t i = 0; i < rows_t; i++) {
        const int32_t row = i < TRAIN_LEN ? i : TRAIN_LEN + m_r.pil[i - TRAIN_LEN];
        m_r.pos_t[i] = a + step * static_cast<double>(row);
    }
    STAGE_BEGIN(m_timers, StageId::PAY_TRAIN);
    TRY(eq_regressors(mf, m_r.pos_t.slice(0, rows_t), sps / 2, stride, m_r.Rt.slice(0, static_cast<ptrdiff_t>(rows_t) * stride)));
    TRY(frank(TRAINING_FRANK_M, m_r.btrain.slice(0, TRAIN_LEN)));
    for (int32_t j = 0; j < npil; j++)
        m_r.btrain[TRAIN_LEN + j] = m_r.ref[j];
    const int32_t counts[2] = {1, 3};
    const Span<const int32_t> count_span(counts, 2);
    Cd w[RX_NT_PAY];
    auto sel = eq_train_select(m_r.Rt, TRAIN_LEN, stride, m_r.btrain.slice(0, TRAIN_LEN), count_span, false, Span<Cd>(w, stride));
    STAGE_END(m_timers);
    if (sel.is_error())
        return sel.error().reword(String::from_literal("payload stage: first training"));
    if (!sel.value().succeeded()) {
        stopped = DemodStatus::PAYLOAD_EQ_NOT_TRAINABLE;
        return false;
    }
    const double nv_train = sel.value().nv;
    if (m_diagnostics)
        note_tap_margin(m_r.Rt, TRAIN_LEN, m_r.btrain.slice(0, TRAIN_LEN), count_span, sel.value().taps, m_diag.tap_margin);
    auto equalised_first = equalise_rows(mf, a, step, sps, TRAIN_LEN, Span<const Cd>(w, RX_NT_PAY), m_r.pay_z.slice(0, block));
    if (equalised_first.is_error())
        return equalised_first.error().reword(String::from_literal("payload stage: first equalisation"));
    // first tracking (pay_track3), then the retraining with the pilots normalised by their tracked gain
    STAGE_BEGIN(m_timers, StageId::PAY_TRACK);
    for (int32_t j = 0; j < npil; j++)
        m_r.zpil[j] = m_r.pay_z[m_r.pil[j]];
    m_tracker.reset();
    m_tracker.clear_margins();
    auto tracked_first = m_tracker.advance(m_r.pil.slice(0, npil), m_r.zpil.slice(0, npil), m_r.ref.slice(0, npil));
    if (tracked_first.is_error())
        return tracked_first.error().reword(String::from_literal("payload stage: first pilot tracking"));
    auto first = m_tracker.payload_track(half, nv_train, block, m_r.pay_gain.slice(0, block));
    STAGE_END(m_timers);
    if (first.is_error())
        return first.error().reword(String::from_literal("payload stage: first tracking"));
    if (m_diagnostics)
        note_half_margin();
    STAGE_BEGIN(m_timers, StageId::PAY_TRAIN);
    if (m_v3b_on)   // V3b needs the known rows undivided (the division below is in place): keep a copy
        memcpy(m_r.Rk.data(), m_r.Rt.data(), static_cast<size_t>(rows_t) * stride * sizeof(Cf));
    for (int32_t j = 0; j < npil; j++) {
        const Cd g(m_r.pay_gain[m_r.pil[j]]);
        for (int32_t c = 0; c < stride; c++) {
            const ptrdiff_t at = static_cast<ptrdiff_t>(TRAIN_LEN + j) * stride + c;
            const Cd q = Cd(m_r.Rt[at]) / g;
            m_r.Rt[at] = Cf(static_cast<float>(q.real()), static_cast<float>(q.imag()));
        }
    }
    // the retraining has no tap-count restriction (rx_v1.payload_stage: train_select(..., const=cs) without the counts (1, 3)): all of EQ_TAP_COUNTS.
    // Task 0092 A (b), DC fit on: the DC regressor u_i = exp(-j w pos_i) (w = 2 pi cfo / FS: the receiver's DC after the derotation), divided by the first gain
    // on the pilot rows like the rows themselves (rx_v1.payload_stage with DC_FIT)
    const double wdc = 2.0 * PI * cfo_hz / FS;
    Cd wfit[RX_NT_PAY + 1];
    if (m_dc_fit_on) {
        for (int32_t i = 0; i < rows_t; i++) {
            const Cd u(std::cos(-wdc * m_r.pos_t[i]), std::sin(-wdc * m_r.pos_t[i]));
            m_r.dc_col[i] = i < TRAIN_LEN ? u : u / Cd(m_r.pay_gain[m_r.pil[i - TRAIN_LEN]]);
        }
    }
    auto sel2 = m_dc_fit_on ? eq_train_select_column(m_r.Rt, rows_t, stride, m_r.btrain.slice(0, rows_t), Span<const int32_t>(), m_r.dc_col.slice(0, rows_t),
                                                     RX_DC_FIT_TOL, Span<Cd>(wfit, stride + 1))
                            : eq_train_select(m_r.Rt, rows_t, stride, m_r.btrain.slice(0, rows_t), Span<const int32_t>(), false, Span<Cd>(wfit, stride));
    STAGE_END(m_timers);
    if (sel2.is_error())
        return sel2.error().reword(String::from_literal("payload stage: second training (with the pilots)"));
    if (!sel2.value().succeeded()) {
        stopped = DemodStatus::PAYLOAD_EQ_NOT_TRAINABLE;
        return false;
    }
    for (int32_t j = 0; j < stride; j++)
        w[j] = wfit[j];
    if (m_dc_fit_on && sel2.value().constant)
        dc_from_weight(wfit[stride], Span<const Cd>(w, stride), wdc, sps / 2);
    if (m_dc_c != Cd(0.0, 0.0) && m_v3b_on)   // the known rows of V3b, undivided, cleaned as every later regressor row (block_regressors)
        dc_clean(m_r.Rk.slice(0, static_cast<ptrdiff_t>(rows_t) * stride), m_r.pos_t.slice(0, rows_t), sps / 2);
    if (m_diagnostics)
        note_tap_margin(m_r.Rt, rows_t, m_r.btrain.slice(0, rows_t), Span<const int32_t>(), sel2.value().taps, m_diag.tap_margin);
    out.payload_taps = sel2.value().taps;
    if (m_v3b_on)
        return payload_v3b(mf, a, step, sps, npil, block, nv_train, sel2.value().taps, Span<const Cd>(w, RX_NT_PAY), out, stopped);
    auto equalised_second = equalise_rows(mf, a, step, sps, TRAIN_LEN, Span<const Cd>(w, RX_NT_PAY), m_r.pay_z.slice(0, block));
    if (equalised_second.is_error())
        return equalised_second.error().reword(String::from_literal("payload stage: second equalisation"));
    STAGE_BEGIN(m_timers, StageId::PAY_TRACK);
    for (int32_t j = 0; j < npil; j++)
        m_r.zpil[j] = m_r.pay_z[m_r.pil[j]];
    m_tracker.reset();
    auto tracked_second = m_tracker.advance(m_r.pil.slice(0, npil), m_r.zpil.slice(0, npil), m_r.ref.slice(0, npil));
    if (tracked_second.is_error())
        return tracked_second.error().reword(String::from_literal("payload stage: second pilot tracking"));
    auto second = m_tracker.payload_track(half, nv_train, block, m_r.pay_gain.slice(0, block));
    STAGE_END(m_timers);
    if (second.is_error())
        return second.error().reword(String::from_literal("payload stage: second tracking"));
    if (m_diagnostics)
        m_diag.pay_ramp_margin = m_tracker.margins().ramp;
    if (m_diagnostics)
        note_half_margin();
    out.payload_half = second.value().half;
    out.payload_nv = second.value().nv;
    STAGE_BEGIN(m_timers, StageId::PAY_TRACK);
    track_normalise(m_r.pay_z.slice(0, block), m_r.pay_gain.slice(0, block), second.value().nv, m_r.pay_zt.slice(0, block),
                    m_r.pay_nv.slice(0, block));
    STAGE_END(m_timers);
    m_pay_n = block;
    out.sinr_pay_train_db = db(1.0 / nv_train);
    double g2 = 0.0;
    for (int32_t j = 0; j < npil; j++) {
        const Cf g = m_r.pay_gain[m_r.pil[j]];
        g2 += static_cast<double>(g.real()) * g.real() + static_cast<double>(g.imag()) * g.imag();
    }
    out.sinr_pay_pilot_db = npil > 0 ? db(g2 / npil / second.value().nv) : std::numeric_limits<double>::quiet_NaN();
    return true;
}

// rx_v1.dc_clean_rows, the estimate: the retraining's DC weight d -> the DC in the matched-filter domain c = -d / beta, beta = sum_k w_k exp(-j w tau_k), tau_k =
// (k - p / 2) step (R w + d u = (R - c U) w); beta = 0 leaves the rows as they are (as Python).
void Demodulator::dc_from_weight(Cd d, Span<const Cd> w, double wdc, int32_t step) {
    if (d == Cd(0.0, 0.0))
        return;
    Cd beta(0.0, 0.0);
    for (ptrdiff_t k = 0; k < w.size(); k++) {
        const double ph = -wdc * static_cast<double>((static_cast<int32_t>(k) - static_cast<int32_t>(w.size()) / 2) * step);
        beta += w[k] * Cd(std::cos(ph), std::sin(ph));
    }
    if (beta == Cd(0.0, 0.0))
        return;
    m_dc_c = -d / beta;
    m_dc_w = wdc;
}

// The V3b end of payload_stage (rx_v1.payload_stage with EQ_V3B): after the retraining (taps w, count `taps`) the carrier ramp of the retrained taps' output at the
// pilots, V3b over the known rows (m_r.Rk, undivided), the payload rows with the interpolated taps, unit gain: pay_zt = z, pay_nv = the window's noise estimate.
// Replaces the second equalise_rows + payload_track + track_normalise (specification docs/cpp-port/v3b-specification.md section 6).
ErrorOr<bool> Demodulator::payload_v3b(Span<const Cf> mf, double a, double step, int32_t sps, int32_t npil, int32_t block, double nv_train, int32_t taps,
                                       Span<const Cd> w, BurstResult& out, DemodStatus& stopped) {
    const int32_t stride = RX_NT_PAY;
    STAGE_BEGIN(m_timers, StageId::PAY_TRACK);
    // z of the retrained taps at the pilot rows (the same eq_apply as the rows of equalise_rows), then the carrier ramp: the first _ramp_and_q of the tracker
    eq_apply(m_r.Rk.slice(static_cast<ptrdiff_t>(TRAIN_LEN) * stride, static_cast<ptrdiff_t>(npil) * stride), npil, stride, w, m_r.zpil.slice(0, npil));
    m_tracker.reset();
    TRY(m_tracker.advance(m_r.pil.slice(0, npil), m_r.zpil.slice(0, npil), m_r.ref.slice(0, npil)));
    const double rho = m_tracker.ramp_rho();
    if (m_diagnostics)
        m_diag.pay_ramp_margin = m_tracker.margins().ramp;
    const V3bInput input{m_r.Rk.slice(0, static_cast<ptrdiff_t>(TRAIN_LEN + npil) * stride), stride, taps, m_r.pil.slice(0, npil), m_r.btrain.slice(0, TRAIN_LEN),
                         m_r.ref.slice(0, npil), w, nv_train, rho, FS / static_cast<double>(sps)};
    const V3bResult solved = m_v3b.solve(input);
    STAGE_END(m_timers);
    if (!solved.succeeded()) {
        stopped = DemodStatus::PAYLOAD_EQ_NOT_TRAINABLE;
        return false;
    }
    TRY(equalise_rows_v3b(mf, a, step, sps, TRAIN_LEN, m_r.pay_zt.slice(0, block)));
    for (int32_t i = 0; i < block; i++)
        m_r.pay_nv[i] = static_cast<float>(solved.nv);
    // rx_v1: g = 1, hw = round(ms 1e-3 FS / (sp PILOT_SPACING)) (round half to even as Python's round)
    out.payload_half = static_cast<int32_t>(std::nearbyint(solved.half_ms * 1e-3 * FS / (static_cast<double>(sps) * PILOT_SPACING)));
    out.payload_nv = solved.nv;
    m_pay_n = block;
    out.sinr_pay_train_db = db(1.0 / nv_train);
    out.sinr_pay_pilot_db = npil > 0 ? db(1.0 / solved.nv) : std::numeric_limits<double>::quiet_NaN();
    return true;
}

// ---------------------------------------------------------------- SINR against the re-encoded bits

// _sinr(hs["z"], insert_pilots(encode_block(bits, HEADER_MODE), 2)); the bits are those of header_pack(header) (see the deviations list)
ErrorOr<void> Demodulator::sinr_header(BurstResult& out) {
    Span<uint8_t> coded = m_r.coded.slice(0, HEADER_CODED_BITS);
    // the decoded header bits of the kept round, as rx_v1.py re-encodes them (task 0085: header_pack(header) refuses a received callsign byte above 0x7F
    // and upper-cases, so re-packing the received header is not the decoded block)
    TRY(m_encoder.encode_codeword(m_r.kept_bits, HEADER_MODE_ID, coded));
    Span<Cf> data = m_r.known_data.slice(0, HEADER_SYMBOLS);
    TRY(qam_map(coded, 2, data));
    Span<Cf> known = m_r.known.slice(0, HEADER_BLOCK);
    TRY(insert_pilots(data, 2, PILOT_SPACING, known));
    out.sinr_hdr_db = sinr_of(m_r.kept_zt, known);
    return {};
}

// _finish(): after a CRC pass of every codeword the decoded bits are re-encoded (they equal the scrambled framed user bytes), pilots inserted, SINR on the block
ErrorOr<void> Demodulator::sinr_payload(const Header& header, int32_t block, BurstResult& out) {
    auto layout = TRY(payload_layout(header.length, header.mode));
    const int32_t bps = MODE_BITS_PER_SYMBOL[header.mode];
    // the decoded bits themselves, as rx_v1.py _finish() re-encodes them (task 0085: no frame_payload / scrambler on the receive path; re-framing the user
    // bytes needs payload_length(user_length(L)) == L, which a hostile header length breaks, e.g. L = 501)
    const Span<const uint8_t> bits = m_payload_decoder.info_bits();
    int32_t bit_offset = 0, symbol_offset = 0;
    for (int32_t cw = 0; cw < layout.n_codewords; cw++) {
        const int32_t k = 8 * layout.bytes[cw];
        Span<uint8_t> coded = m_r.coded.slice(0, layout.coded[cw]);
        auto encoded = m_encoder.encode_codeword(bits.slice(bit_offset, k), header.mode, coded);
        if (encoded.is_error())
            return encoded.error().reword(String::format("known payload symbols: codeword %d, encoding", cw));
        auto mapped = qam_map(coded, bps, m_r.known_data.slice(symbol_offset, layout.symbols[cw]));
        if (mapped.is_error())
            return mapped.error().reword(String::format("known payload symbols: codeword %d, mapping", cw));
        bit_offset += k;
        symbol_offset += layout.symbols[cw];
    }
    Span<Cf> known = m_r.known.slice(0, block);
    TRY(insert_pilots(m_r.known_data.slice(0, layout.n_data), bps, PILOT_SPACING, known));
    out.sinr_pay_db = sinr_of(m_r.pay_zt.slice(0, block), known);
    return {};
}

// ---------------------------------------------------------------- one candidate

// rx_v1.receive() for the cells of one candidate: the ambiguity rounds, the header, the payload
ErrorOr<BurstResult> Demodulator::demodulate(Span<const Cf> y, int64_t y0, const SearchCandidate& candidate) {
#ifdef MODULE_STAGE_TIMING
    // the timers belong to this object; the tracker and the grid get their address now (it changes when the Demodulator is moved), the call is closed on every return
    struct CallScope {
        NonNull<StageTimers> timers;
        explicit CallScope(NonNull<StageTimers> t) : timers(t) { timers->start_call(); }
        ~CallScope() { timers->end_call(); }
    } call_scope{NonNull<StageTimers>(m_stage_timers)};
    m_timers = NonNull<StageTimers>(m_stage_timers);
    m_tracker.set_stage_timers(m_timers, StageId::TRK_FFT, StageId::TRK_MAG);
    m_grid.set_stage_timers(m_timers);
#endif
    const double nan = std::numeric_limits<double>::quiet_NaN();
    BurstResult r;
    memset(static_cast<void*>(&r), 0, sizeof(r));
    r.status = DemodStatus::NO_HEADER;
    r.round = -1;
    r.header = header_defaults();
    r.sinr_hdr_train_db = nan;
    r.sinr_hdr_db = nan;
    r.header_nv = nan;
    r.payload_nv = nan;
    r.sinr_pay_train_db = nan;
    r.sinr_pay_pilot_db = nan;
    r.sinr_pay_db = nan;
    r.sfo_ppm = 0.0;
    r.clock_best = -1;
    for (int32_t i = 0; i < CLOCK_GRID_POINTS; i++)
        r.clock_costs[i] = nan;
    m_diag = DemodDiagnostics{NO_MARGIN, NO_MARGIN, NO_MARGIN, NO_MARGIN, NO_MARGIN, NO_MARGIN, NO_MARGIN, NO_MARGIN, NO_MARGIN, NO_MARGIN};
    m_pay_n = 0;
    m_user_n = 0;

    // header stage and decode: rounds over the ambiguity cells (receive(): the later cells only when no header with a valid CRC and VERSION is kept)
    bool have = false;
    Header kept = header_defaults();
    const int32_t n_rounds = candidate.n_cells < DEMOD_AMBIGUITY_CELLS ? candidate.n_cells : DEMOD_AMBIGUITY_CELLS;
    for (int32_t round = 0; round < n_rounds; round++) {
        if (have && header_accepted(kept))
            break;
        const SearchCell cell = candidate.cells[round];   // a copy (24 bytes)
        STAGE_BEGIN(m_timers, StageId::REFINE);
        const RefineResult rr = m_refiner.refine(y, y0, cell.n0, cell.cfo_hz);
        STAGE_END(m_timers);
        if (!rr.valid)
            continue;
        double sinr_train = nan;
        int32_t taps = 0;
        HeaderTrack track;
        memset(static_cast<void*>(&track), 0, sizeof(track));
        DemodStatus round_stopped = DemodStatus::NO_HEADER;
        auto stage = header_stage(y, y0, rr.start_f, rr.cfo_hz, sinr_train, taps, track, round_stopped);
        if (stage.is_error())
            return stage.error().reword(String::format("demodulate: header stage, round %d", round));
        if (round_stopped == DemodStatus::HEADER_EQ_NOT_TRAINABLE)
            r.rounds_eq_not_trainable++;
        else if (round_stopped == DemodStatus::HEADER_POSITIONS_OUTSIDE)
            r.rounds_positions_outside++;
        if (!stage.value())
            continue;
        Header h = header_defaults();
        STAGE_BEGIN(m_timers, StageId::HDR_DECODE);
        auto decoded = m_header_decoder.decode(m_r.hdr_zt, m_r.hdr_nv, h);   // ERASED: h = defaults with crc_ok false, as a failed CRC
        if (decoded.is_error())
            return decoded.error().reword(String::format("demodulate: header decode, round %d", round));
        STAGE_END(m_timers);
        r.rounds_run++;
        if (header_replaces(h, have, kept)) {
            kept = h;
            have = true;
            for (int32_t i = 0; i < HEADER_BLOCK; i++) {
                m_r.kept_zt[i] = m_r.hdr_zt[i];
                m_r.kept_nv[i] = m_r.hdr_nv[i];
            }
            const Span<const uint8_t> hdr_bits = m_header_decoder.info_bits();
            for (int32_t i = 0; i < HEADER_INFO_BITS; i++)
                m_r.kept_bits[i] = hdr_bits[i];
            r.round = round;
            r.start = rr.start;
            r.start_f = rr.start_f;
            r.cfo_hz = rr.cfo_hz;
            r.header_taps = taps;
            r.header_local = track.local;
            m_diag.header_tap_margin = m_round_tap_margin;
            m_diag.header_global_margin = m_round_global_margin;
            m_diag.header_ramp_margin = m_round_ramp_margin;
            r.header_nv = track.nv;
            r.sinr_hdr_train_db = sinr_train;
        }
    }
    if (!have) {
        // Task 0089 A.3, interpretation A3-a: when no header is kept and rounds failed for different causes, the burst reports the most advanced cause
        // any round reached. The equaliser training comes after the positions check in header_stage, so HEADER_EQ_NOT_TRAINABLE wins over
        // HEADER_POSITIONS_OUTSIDE, whatever the order of the cells; the counts keep every round's cause.
        if (r.rounds_eq_not_trainable > 0)
            r.status = DemodStatus::HEADER_EQ_NOT_TRAINABLE;
        else if (r.rounds_positions_outside > 0)
            r.status = DemodStatus::HEADER_POSITIONS_OUTSIDE;
        return r;
    }
    r.header = kept;
    r.header_ok = header_accepted(kept);
    if (!r.header_ok) {
        r.status = DemodStatus::HEADER_FAILED;
        r.diag = m_diag;
        return r;
    }
    STAGE_BEGIN(m_timers, StageId::SINR);
    auto header_sinr = sinr_header(r);
    if (header_sinr.is_error())
        return header_sinr.error().reword(String::from_literal("demodulate: header SINR"));
    STAGE_END(m_timers);
    r.has_payload = header_has_payload(kept);
    r.burst_samples = static_cast<int64_t>(HEADER_ROWS) * BASE_SPS;
    if (!r.has_payload) {
        r.status = DemodStatus::HEADER_ONLY;
        r.diag = m_diag;
        return r;
    }
    // payload
    r.status = DemodStatus::PAYLOAD_BAD_FIELDS;
    if (kept.rate >= PAYLOAD_SPS_COUNT) {
        r.diag = m_diag;
        return r;
    }
    auto layout = payload_layout(kept.length, kept.mode);
    if (layout.is_error()) {
        r.diag = m_diag;
        return r;
    }
    const int32_t n_data = layout.value().n_data;
    const int32_t block = pilot_block_length(n_data, PILOT_SPACING);
    r.burst_samples += static_cast<int64_t>(TRAIN_LEN + block) * PAYLOAD_SPS[kept.rate];
    r.n_codewords = layout.value().n_codewords;
    if (block > m_max_block) {
        r.status = DemodStatus::PAYLOAD_TOO_LONG;
        r.diag = m_diag;
        return r;
    }
    DemodStatus stopped = DemodStatus::PAYLOAD_DECODED;   // overwritten whenever the stage stops
    auto payload = payload_stage(y, y0, r.start_f, r.cfo_hz, kept.rate, n_data, MODE_BITS_PER_SYMBOL[kept.mode], r, stopped);
    if (payload.is_error())
        return payload.error().reword(String::from_literal("demodulate: payload stage"));
    if (!payload.value()) {
        r.status = stopped;
        r.diag = m_diag;
        return r;
    }
    m_user_n = TRY(user_length(kept.length));
    uint8_t cw_ok[MAX_CODEWORDS];
    STAGE_BEGIN(m_timers, StageId::PAY_DECODE);
    auto decoded = m_payload_decoder.decode_payload(m_r.pay_zt.slice(0, block), m_r.pay_nv.slice(0, block), kept.length, kept.mode, kept.seq,
                                                    PILOT_SPACING, m_r.user.slice(0, m_user_n), Span<uint8_t>(cw_ok, r.n_codewords));
    STAGE_END(m_timers);
    if (decoded.is_error())
        return decoded.error().reword(String::from_literal("demodulate: payload decode"));
    r.status = DemodStatus::PAYLOAD_DECODED;
    r.user_bytes = decoded.value().user_bytes;
    r.payload_ok = decoded.value().all_ok;
    r.bitmap = decoded.value().bitmap;
    r.n_erased = decoded.value().n_erased;
    for (int32_t i = 0; i < r.n_codewords; i++)
        r.cw_ok[i] = cw_ok[i];
    if (r.payload_ok) {
        STAGE_BEGIN(m_timers, StageId::SINR);
        auto payload_sinr = sinr_payload(kept, block, r);
        if (payload_sinr.is_error())
            return payload_sinr.error().reword(String::from_literal("demodulate: payload SINR"));
        STAGE_END(m_timers);
    }
    r.diag = m_diag;
    return r;
}

}  // namespace modem
