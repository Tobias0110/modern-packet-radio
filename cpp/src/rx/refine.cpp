// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "rx/refine.h"

#include <cmath>
#include <utility>

#include "base/check.h"
#include "base/frame_geometry.h"
#include "modem_constants.h"
#include "tx/pilots.h"
#include "tx/pulse.h"
#include "tx/sequences.h"

namespace modem {

typedef std::complex<float> Cf;

namespace {

// Constant geometry (task 0087 A.4, audit row 44): the header block is pilot_block_length(HEADER_SYMBOLS, PILOT_SPACING) symbols, the mask of pilot_mask has
// block - HEADER_SYMBOLS set entries, and the closed form is_pilot_position (rx/demodulator, rx/header_decode) agrees: no received value enters
static_assert(pilot_block_length(HEADER_SYMBOLS, PILOT_SPACING) == HEADER_SYMBOLS_WITH_PILOTS, "the header block is pilot_block_length(HEADER_SYMBOLS, PILOT_SPACING) symbols");
static_assert(HEADER_SYMBOLS_WITH_PILOTS - HEADER_SYMBOLS == REFINE_HEADER_PILOTS, "the header block has REFINE_HEADER_PILOTS pilots (the entries pilot_mask sets)");
static_assert(count_pilot_positions(HEADER_SYMBOLS_WITH_PILOTS, HEADER_SYMBOLS, PILOT_SPACING) == REFINE_HEADER_PILOTS, "is_pilot_position finds REFINE_HEADER_PILOTS pilots in the header block");

const int32_t SPS = BASE_SPS;                         // 32
const int32_t N_OFFS = 2 * REFINE_SEARCH * SPS + 1;   // 193
const int32_t N_MFO = N_OFFS + (PREAMBLE_LEN - 1) * SPS;   // 2209
const int32_t HALF = PREAMBLE_LEN / 2;
const double PI = 3.14159265358979323846;

// one matched filter output at window index i (centred 513-tap FIR over the derotated window, zeros outside)
Cf mf_output(Span<const Cf> seg, Span<const float> h, int32_t i) {
    const int32_t length = static_cast<int32_t>(seg.size());
    const int32_t half = REFINE_MF_TAPS / 2;
    // mf[i] = sum_k h[k] seg[i + half - k], 0 <= i + half - k < length
    int32_t k0 = i + half - (length - 1);
    if (k0 < 0)
        k0 = 0;
    int32_t k1 = i + half;
    if (k1 > REFINE_MF_TAPS - 1)
        k1 = REFINE_MF_TAPS - 1;
    float re = 0.0f, im = 0.0f;
    for (int32_t k = k0; k <= k1; k++) {
        const Cf v = seg[i + half - k];
        re += h[k] * v.real();
        im += h[k] * v.imag();
    }
    return Cf(re, im);
}

}  // namespace

Refiner::Refiner(Buffer<float>&& mf, Buffer<Cf>&& pre, Buffer<Cf>&& seg, Buffer<Cf>&& mfo, Buffer<int32_t>&& hdr_pilot, Buffer<Cf>&& hdr_ref)
    : m_mf(std::move(mf)), m_pre(std::move(pre)), m_seg(std::move(seg)), m_mfo(std::move(mfo)), m_hdr_pilot(std::move(hdr_pilot)),
      m_hdr_ref(std::move(hdr_ref)) {}

Refiner::Refiner(Refiner&& other)
    : m_mf(std::move(other.m_mf)), m_pre(std::move(other.m_pre)), m_seg(std::move(other.m_seg)), m_mfo(std::move(other.m_mfo)),
      m_hdr_pilot(std::move(other.m_hdr_pilot)), m_hdr_ref(std::move(other.m_hdr_ref)) {}

ErrorOr<Refiner> Refiner::create() {
    auto mf = TRY(Buffer<float>::create(REFINE_MF_TAPS));
    auto pre = TRY(Buffer<Cf>::create(PREAMBLE_LEN));
    auto seg = TRY(Buffer<Cf>::create(REFINE_WINDOW_LENGTH));
    auto mfo = TRY(Buffer<Cf>::create(N_MFO));
    auto pilot = TRY(Buffer<int32_t>::create(REFINE_HEADER_PILOTS));
    auto ref = TRY(Buffer<Cf>::create(REFINE_HEADER_PILOTS));
    TRY(rrc_taps(RRC_ALPHA, SPS, RRC_SPAN, 0.0, mf.span()));   // plain RRC (frame_v1._rrc(32) without the TX Kaiser window)
    TRY(frank(8, pre.span()));
    Buffer<uint8_t> mask = TRY(Buffer<uint8_t>::create(HEADER_SYMBOLS_WITH_PILOTS));
    TRY(pilot_mask(HEADER_SYMBOLS, PILOT_SPACING, mask.span()));
    // the mask has pilot_block_length(HEADER_SYMBOLS, PILOT_SPACING) - HEADER_SYMBOLS set entries, which the static_asserts above equal to
    // REFINE_HEADER_PILOTS (task 0087 A.4: they replaced the run-time checks of audit row 44 and its ABOVE_CAPACITY sibling)
    int32_t n = 0;
    for (int32_t i = 0; i < HEADER_SYMBOLS_WITH_PILOTS; i++)
        if (mask[i] != 0)
            pilot[n++] = PREAMBLE_LEN + i;
    TRY(pilot_values(2, ref.span()));
    return Refiner(std::move(mf), std::move(pre), std::move(seg), std::move(mfo), std::move(pilot), std::move(ref));
}

RefineResult Refiner::refine(Span<const Cf> y, int64_t y0, int64_t n0, double cfo_hz) {
    RefineResult res;
    res.valid = false;
    res.start = 0;
    res.start_f = 0.0;
    res.cfo_hz = 0.0;
    const int64_t lo = n0 - REFINE_WINDOW_BEFORE;
    const int64_t hi = n0 + (SYNC_HEADER_TOTAL + REFINE_SEARCH + REFINE_MARGIN) * static_cast<int64_t>(SPS);
    if (lo < y0 || hi > y0 + y.size())
        return res;
    const int32_t length = static_cast<int32_t>(hi - lo);   // 9152
    // derotate: y x exp(-2 pi j cfo (k + lo) / FS), phase in double (anchored every 1024 samples, recursion inside)
    for (int32_t b0 = 0; b0 < length; b0 += 1024) {
        const double cycles = cfo_hz * static_cast<double>(lo + b0) / FS;
        const double ang = -2.0 * PI * (cycles - std::floor(cycles));
        const double w = -2.0 * PI * cfo_hz / FS;
        double cr = std::cos(ang), ci = std::sin(ang);
        const double sr = std::cos(w), si = std::sin(w);
        const int32_t end = b0 + 1024 < length ? b0 + 1024 : length;
        for (int32_t k = b0; k < end; k++) {
            const Cf v = y[lo - y0 + k];
            m_seg[k] = Cf(static_cast<float>(v.real() * cr - v.imag() * ci), static_cast<float>(v.real() * ci + v.imag() * cr));
            const double nr = cr * sr - ci * si;
            ci = cr * si + ci * sr;
            cr = nr;
        }
    }
    // matched filter at the contiguous outputs around the preamble: window index of (n0 - 96) is 416 - 96 = 320
    const int32_t first = REFINE_WINDOW_BEFORE - REFINE_SEARCH * SPS;
    for (int32_t j = 0; j < N_MFO; j++)
        m_mfo[j] = mf_output(m_seg.const_span().slice(0, length), m_mf.const_span(), first + j);
    double c[N_OFFS];
    for (int32_t o = 0; o < N_OFFS; o++) {
        double re = 0.0, im = 0.0;
        for (int32_t i = 0; i < PREAMBLE_LEN; i++) {
            const Cf m = m_mfo[o + SPS * i];
            const Cf p = m_pre[i];   // sum M conj(pre)
            re += static_cast<double>(m.real()) * p.real() + static_cast<double>(m.imag()) * p.imag();
            im += static_cast<double>(m.imag()) * p.real() - static_cast<double>(m.real()) * p.imag();
        }
        c[o] = std::sqrt(re * re + im * im);
    }
    int32_t imax = 0;
    for (int32_t o = 1; o < N_OFFS; o++)
        if (c[o] > c[imax])
            imax = o;
    double frac = 0.0;
    if (imax > 0 && imax < N_OFFS - 1) {
        const double a = c[imax - 1], b = c[imax], e = c[imax + 1];
        const double den = a - 2.0 * b + e;
        if (den != 0.0) {
            frac = 0.5 * (a - e) / den;
            frac = frac < -1.0 ? -1.0 : (frac > 1.0 ? 1.0 : frac);
        }
    }
    const int64_t start = n0 + (imax - REFINE_SEARCH * SPS);
    // header-stage symbols z[k] = mf[start - lo + 32 k], k < 260 (the first 64 are inside the contiguous range only for some starts)
    const int32_t base = static_cast<int32_t>(start - lo);
    double q_re[2 + REFINE_HEADER_PILOTS], q_im[2 + REFINE_HEADER_PILOTS];
    double halves_re[2] = {0.0, 0.0}, halves_im[2] = {0.0, 0.0};
    for (int32_t k = 0; k < PREAMBLE_LEN; k++) {
        const Cf z = mf_output(m_seg.const_span().slice(0, length), m_mf.const_span(), base + SPS * k);
        const Cf p = m_pre[k];
        const int32_t h = k / HALF;
        halves_re[h] += static_cast<double>(p.real()) * z.real() + static_cast<double>(p.imag()) * z.imag();   // vdot: conj(pre) x z
        halves_im[h] += static_cast<double>(p.real()) * z.imag() - static_cast<double>(p.imag()) * z.real();
    }
    q_re[0] = halves_re[0];
    q_im[0] = halves_im[0];
    q_re[1] = halves_re[1];
    q_im[1] = halves_im[1];
    for (int32_t j = 0; j < REFINE_HEADER_PILOTS; j++) {
        const Cf z = mf_output(m_seg.const_span().slice(0, length), m_mf.const_span(), base + SPS * m_hdr_pilot[j]);
        const Cf r = m_hdr_ref[j];   // z x conj(ref)
        q_re[2 + j] = static_cast<double>(z.real()) * r.real() + static_cast<double>(z.imag()) * r.imag();
        q_im[2 + j] = static_cast<double>(z.imag()) * r.real() - static_cast<double>(z.real()) * r.imag();
    }
    // np.unwrap(np.angle(q))
    double ph[2 + REFINE_HEADER_PILOTS];
    ph[0] = std::atan2(q_im[0], q_re[0]);
    double offset = 0.0;
    for (int32_t j = 1; j < 2 + REFINE_HEADER_PILOTS; j++) {
        const double raw = std::atan2(q_im[j], q_re[j]);
        const double dd = raw - std::atan2(q_im[j - 1], q_re[j - 1]);
        double ddmod = std::fmod(dd + PI, 2.0 * PI);
        if (ddmod < 0.0)
            ddmod += 2.0 * PI;
        ddmod -= PI;
        if (ddmod == -PI && dd > 0.0)
            ddmod = PI;
        double adj = ddmod - dd;
        if (std::fabs(dd) < PI)
            adj = 0.0;
        offset += adj;
        ph[j] = raw + offset;
    }
    // weighted least-squares line: minimise sum w^2 (ph - a - b pos)^2
    double pos[2 + REFINE_HEADER_PILOTS], w2[2 + REFINE_HEADER_PILOTS];
    pos[0] = (HALF - 1) / 2.0;
    pos[1] = HALF + (HALF - 1) / 2.0;
    w2[0] = w2[1] = static_cast<double>(HALF);   // (sqrt 32)^2
    for (int32_t j = 0; j < REFINE_HEADER_PILOTS; j++) {
        pos[2 + j] = m_hdr_pilot[j];
        w2[2 + j] = 1.0;
    }
    double sw = 0.0, sx = 0.0, sy = 0.0, sxx = 0.0, sxy = 0.0;
    for (int32_t j = 0; j < 2 + REFINE_HEADER_PILOTS; j++) {
        sw += w2[j];
        sx += w2[j] * pos[j];
        sy += w2[j] * ph[j];
        sxx += w2[j] * pos[j] * pos[j];
        sxy += w2[j] * pos[j] * ph[j];
    }
    const double slope = (sw * sxy - sx * sy) / (sw * sxx - sx * sx);
    double corr = slope * BASE_RATE / (2.0 * PI);
    corr = corr < -REFINE_CLIP_HZ ? -REFINE_CLIP_HZ : (corr > REFINE_CLIP_HZ ? REFINE_CLIP_HZ : corr);
    res.valid = true;
    res.start = start;
    res.start_f = static_cast<double>(start) + frac;
    res.cfo_hz = cfo_hz + corr;
    return res;
}

}  // namespace modem
