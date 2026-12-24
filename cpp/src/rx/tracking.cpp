// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "rx/tracking.h"

#include <cmath>
#include <utility>

#include "base/check.h"
#include "base/string.h"
#include "modem_constants.h"

namespace modem {

typedef std::complex<float> Cf;
typedef std::complex<double> Cd;

namespace {

const double PI = 3.14159265358979323846;
const int32_t GRID_ANCHOR = 64;   // track_global: the phasor of a pilot is re-anchored by cos / sin every 64 grid steps

inline Cd to_double(Cf v) { return Cd(static_cast<double>(v.real()), static_cast<double>(v.imag())); }

// Complex division in double without the NaN-recovery call of std::complex (-fcx-limited-range formula; the divisor is a pilot value or a gain).
inline Cd divide(Cd a, Cd b) {
    const double d = b.real() * b.real() + b.imag() * b.imag();
    return Cd((a.real() * b.real() + a.imag() * b.imag()) / d, (a.imag() * b.real() - a.real() * b.imag()) / d);
}

inline double magnitude(Cd v) { return std::hypot(v.real(), v.imag()); }

inline double squared_magnitude(Cd v) { return v.real() * v.real() + v.imag() * v.imag(); }

int32_t log2_of(int32_t n) {   // n is a power of two
    int32_t bits = 0;
    while ((1 << bits) < n)
        bits++;
    return bits;
}

// numpy.mod(a, b) for b > 0
inline double float_mod(double a, double b) {
    double r = std::fmod(a, b);
    if (r != 0.0) {
        if (r < 0.0)
            r += b;
    } else {
        r = std::copysign(0.0, b);
    }
    return r;
}

// np.unwrap(angle(a)) of the first m values of a into out
void unwrap_angles(Span<const Cd> a, int32_t m, Span<double> out) {
    if (m == 0)
        return;
    out[0] = std::atan2(a[0].imag(), a[0].real());
    double correction_sum = 0.0;
    double previous = out[0];
    for (int32_t i = 1; i < m; i++) {
        const double p = std::atan2(a[i].imag(), a[i].real());
        const double dd = p - previous;
        double ddmod = float_mod(dd + PI, 2.0 * PI) - PI;
        if (ddmod == -PI && dd > 0.0)
            ddmod = PI;
        double correct = ddmod - dd;
        if (std::fabs(dd) < PI)
            correct = 0.0;
        correction_sum += correct;
        out[i] = p + correction_sum;
        previous = p;
    }
}

}  // namespace

int32_t track_half_window(int32_t sps) {
    const double v = std::nearbyint(RX_TRACK_MS * 1e-3 * FS / (static_cast<double>(sps) * PILOT_SPACING));   // Python round(): half to even
    const double clipped = v < 2.0 ? 2.0 : (v > 12.0 ? 12.0 : v);
    return static_cast<int32_t>(clipped);
}

void track_normalise(Span<const Cf> z, Span<const Cf> gain, double nv, Span<Cf> zt, Span<float> nv_symbol) {
    const ptrdiff_t n = z.size();
    // impossible by construction: every call slices gain, zt and nv_symbol with the size of z (HEADER_BLOCK constants; payload_stage slices pay_z,
    // pay_gain, pay_zt, pay_nv with the same block, after the block > m_max_block status)
    if (gain.size() != n || zt.size() != n || nv_symbol.size() != n)
        fatal("track_normalise: span sizes differ");
    for (ptrdiff_t i = 0; i < n; i++) {
        const Cd g = to_double(gain[i]);
        const Cd v = divide(to_double(z[i]), g);
        zt[i] = Cf(static_cast<float>(v.real()), static_cast<float>(v.imag()));
        nv_symbol[i] = static_cast<float>(nv / squared_magnitude(g));
    }
}

// ---------------------------------------------------------------- construction

PilotTracker::PilotTracker(Fft&& f32, Fft&& f64, Fft&& f128, Fft&& f256, Fft&& f512, Fft&& f1024, Fft&& f2048, Fft&& f4096, FftBank&& big, Store&& store)
    : m_fft{std::move(f32), std::move(f64), std::move(f128), std::move(f256), std::move(f512), std::move(f1024), std::move(f2048), std::move(f4096)},
      m_big(std::move(big)),
      m_s(std::move(store)),
      m_count(0),
      m_info(),
      m_margins{NO_TRACK_MARGIN, NO_TRACK_MARGIN},
      m_spectrum_nfft(0) {
    set_views();
    reset();
}

PilotTracker::PilotTracker(PilotTracker&& other)
    : m_fft{std::move(other.m_fft[0]), std::move(other.m_fft[1]), std::move(other.m_fft[2]), std::move(other.m_fft[3]),
            std::move(other.m_fft[4]), std::move(other.m_fft[5]), std::move(other.m_fft[6]), std::move(other.m_fft[7])},
      m_big(std::move(other.m_big)),
      m_s(std::move(other.m_s)),
      m_count(other.m_count),
      m_info(other.m_info),
      m_margins(other.m_margins),
      m_spectrum_nfft(other.m_spectrum_nfft) {
    set_views();
}

PilotTracker::~PilotTracker() {}

// The per-pilot views of the store.
void PilotTracker::set_views() {
    const ptrdiff_t m = m_s.ints.size() / 2;
    m_pos = m_s.ints.slice(0, m);
    m_diff = m_s.ints.slice(m, m);
    m_z = m_s.floats.slice(0, m);
    m_ref = m_s.floats.slice(m, m);
    m_h = m_s.doubles.slice(0, m);
    m_amp = m_s.doubles.slice(m, m);
    m_phase = m_s.doubles.slice(2 * m, m);
    m_r = m_s.complexes.slice(0, m);
    m_q = m_s.complexes.slice(m, m);
    m_a = m_s.complexes.slice(2 * m, m);
    m_gp = m_s.complexes.slice(3 * m, m);
    m_spectrum = m_s.spectrum.span();
    m_grid = m_s.grid.span();
}

ErrorOr<PilotTracker> PilotTracker::create(int32_t max_pilots) {
    if (max_pilots < 1)
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::format("PilotTracker: max_pilots %d must be positive", max_pilots)};
    int32_t nfft_max = 32;
    while (nfft_max < TRACK_RAMP_OVERSAMPLE * (max_pilots - 1) && nfft_max <= (1 << TRACK_FFT_BIG_MAX_LOG2))
        nfft_max <<= 1;
    if (nfft_max > (1 << TRACK_FFT_BIG_MAX_LOG2))
        return Error{ErrorCode::SIZE_OUT_OF_RANGE, String::format("PilotTracker: %d pilots need an FFT above %d points", max_pilots, 1 << TRACK_FFT_BIG_MAX_LOG2)};
    auto f32 = TRY(Fft::create(32));
    auto f64 = TRY(Fft::create(64));
    auto f128 = TRY(Fft::create(128));
    auto f256 = TRY(Fft::create(256));
    auto f512 = TRY(Fft::create(512));
    auto f1024 = TRY(Fft::create(1024));
    auto f2048 = TRY(Fft::create(2048));
    auto f4096 = TRY(Fft::create(4096));

    auto big = TRY(FftBank::create(nfft_max, TRACK_RAMP_FFT_PFFFT_MASK));   // 8192 .. nfft_max, one shared work array
    auto ints = TRY(Buffer<int32_t>::create(2 * static_cast<ptrdiff_t>(max_pilots)));
    auto floats = TRY(Buffer<Cf>::create(2 * static_cast<ptrdiff_t>(max_pilots)));
    auto doubles = TRY(Buffer<double>::create(3 * static_cast<ptrdiff_t>(max_pilots)));
    auto complexes = TRY(Buffer<Cd>::create(4 * static_cast<ptrdiff_t>(max_pilots)));
    auto spectrum = TRY(Buffer<Cf>::create(nfft_max));
    auto grid = TRY(Buffer<Cd>::create(TRACK_GLOBAL_GRID));
    Store store(std::move(ints), std::move(floats), std::move(doubles), std::move(complexes), std::move(spectrum),
                std::move(grid));
    return PilotTracker(std::move(f32), std::move(f64), std::move(f128), std::move(f256), std::move(f512), std::move(f1024),
                        std::move(f2048), std::move(f4096), std::move(big), std::move(store));
}

void PilotTracker::reset() {
    m_count = 0;
    m_spectrum_nfft = 0;
    m_info = TrackInfo();
    m_info.ramp_bin = -1;
    m_info.grid_bin = -1;
}

// ---------------------------------------------------------------- state + advance

ErrorOr<void> PilotTracker::advance(Span<const int32_t> pos, Span<const Cf> z, Span<const Cf> ref) {
    const ptrdiff_t n = pos.size();
    // impossible by construction: every caller slices pos, z and ref with the same pilot count (the constant 14 of the header; npil = block - n_data
    // of the one layout in the payload; ClockGrid::cost with npil)
    if (z.size() != n || ref.size() != n)
        fatal("PilotTracker::advance: pos, z and ref sizes differ");
    if (m_count + n > capacity())
        return Error{ErrorCode::ABOVE_CAPACITY, String::format("PilotTracker::advance: %d + %td pilots exceed the capacity %d", m_count, n, capacity())};
    int32_t previous = m_count > 0 ? m_pos[m_count - 1] : -1;
    for (ptrdiff_t i = 0; i < n; i++) {
        if (pos[i] <= previous)
            return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("PilotTracker::advance: pilot position %d does not follow %d", pos[i], previous)};
        previous = pos[i];
    }
    for (ptrdiff_t i = 0; i < n; i++) {
        const int32_t k = m_count + static_cast<int32_t>(i);
        m_pos[k] = pos[i];
        m_z[k] = z[i];
        m_ref[k] = ref[i];
        m_r[k] = divide(to_double(z[i]), to_double(ref[i]));
    }
    m_count += static_cast<int32_t>(n);
    return {};
}

// ---------------------------------------------------------------- _ramp_and_q

void PilotTracker::transform(int32_t nfft) {
    const Span<Cf> data = m_spectrum;
    if (nfft <= 4096) {
        m_fft[log2_of(nfft) - TRACK_FFT_SMALL_LOG2_MIN].forward(data.slice(0, nfft), data.slice(0, nfft));
    } else {
        m_big.forward(nfft, data.slice(0, nfft));   // the spectrum buffer is 64-byte aligned (PFFFT needs 16)
    }
}

// rx_v1_eq._ramp_and_q: returns rho (rad per symbol; 0 with 4 pilots or fewer) and leaves q = r exp(-j rho pos) in m_q.
double PilotTracker::estimate_ramp() {
    const int32_t m = m_count;
    double rho = 0.0;
    m_spectrum_nfft = 0;
    m_info.ramp_bin = -1;
    m_info.ramp_nfft = 0;
    if (m >= TRACK_RAMP_MIN_PILOTS) {
        const int32_t len = m - 1;   // the closing pilot is not on the grid
        int32_t nfft = 32;
        while (nfft < TRACK_RAMP_OVERSAMPLE * len)
            nfft <<= 1;
        // step = np.median(np.diff(pos)) of all m - 1 spacings
        for (int32_t i = 0; i < len; i++)
            m_diff[i] = m_pos[i + 1] - m_pos[i];
        for (int32_t gap = len / 2; gap > 0; gap /= 2) {   // shell sort (no std::sort: style guide 2.2)
            for (int32_t i = gap; i < len; i++) {
                const int32_t v = m_diff[i];
                int32_t j = i;
                while (j >= gap && m_diff[j - gap] > v) {
                    m_diff[j] = m_diff[j - gap];
                    j -= gap;
                }
                m_diff[j] = v;
            }
        }
        const double step = (len % 2 == 1) ? static_cast<double>(m_diff[len / 2]) : 0.5 * (static_cast<double>(m_diff[len / 2 - 1]) + m_diff[len / 2]);
        for (int32_t i = 0; i < len; i++)
            m_spectrum[i] = Cf(static_cast<float>(m_r[i].real()), static_cast<float>(m_r[i].imag()));
        for (int32_t i = len; i < nfft; i++)
            m_spectrum[i] = Cf(0.0f, 0.0f);
        STAGE_BEGIN(m_timers, m_fft_stage);
        transform(nfft);
        STAGE_END(m_timers);
        STAGE_BEGIN(m_timers, m_mag_stage);
        // argmax of |X| as argmax of |X|^2 (task 0076 item 2c; the same order in exact arithmetic, one hypot per bin saved: the value is a float32 pair squared in
        // double, exact products, one rounding of the sum). Bins whose squares differ by less than a double rounding can compare differently from the old |X| loop:
        // a float32 tie of the kind the 0074 rule counts, not a behaviour change. |X| of the winner and of the runner-up is taken afterwards.
        int32_t k = 0;
        int32_t k_runner = -1;   // the bin of the largest value of any other bin (diagnostics)
        double best2 = squared_magnitude(to_double(m_spectrum[0]));
        double runner2 = 0.0;
        for (int32_t i = 1; i < nfft; i++) {
            const double x2 = squared_magnitude(to_double(m_spectrum[i]));
            if (x2 > best2) {   // the first maximum (np.argmax)
                runner2 = best2;
                k_runner = k;
                best2 = x2;
                k = i;
            } else if (x2 > runner2) {
                runner2 = x2;
                k_runner = i;
            }
        }
        const double best = magnitude(to_double(m_spectrum[k]));
        const double runner = k_runner >= 0 ? magnitude(to_double(m_spectrum[k_runner])) : 0.0;
        STAGE_END(m_timers);
        if (best > 0.0 && (best - runner) / best < m_margins.ramp)
            m_margins.ramp = (best - runner) / best;
        const double a = magnitude(to_double(m_spectrum[(k + nfft - 1) % nfft]));
        const double c = magnitude(to_double(m_spectrum[(k + 1) % nfft]));
        const double den = a - 2.0 * best + c;
        const double d = den != 0.0 ? 0.5 * (a - c) / den : 0.0;
        double f = (static_cast<double>(k) + d) / static_cast<double>(nfft);
        f -= std::nearbyint(f);
        rho = 2.0 * PI * f / step;
        m_spectrum_nfft = nfft;
        m_info.ramp_bin = k;
        m_info.ramp_nfft = nfft;
    }
    for (int32_t i = 0; i < m; i++) {
        const double phase = rho * static_cast<double>(m_pos[i]);
        m_q[i] = m_r[i] * Cd(std::cos(phase), -std::sin(phase));
    }
    m_info.rho = rho;
    return rho;
}

double PilotTracker::ramp_rho() { return estimate_ramp(); }

double PilotTracker::ramp_magnitude(int32_t bin) const {
    if (m_spectrum_nfft == 0 || bin < 0 || bin >= m_spectrum_nfft)
        return 0.0;
    return magnitude(to_double(m_spectrum[bin]));
}

// ---------------------------------------------------------------- _local_fit, _expand

// rx_v1_eq._local_fit on m_q: m_a (fitted value at every pilot) and, with want_h, m_h (diagonal of the hat matrix).
void PilotTracker::local_fit(int32_t half, bool want_h) {
    const int32_t m = m_count;
    const int32_t w = m < 2 * half + 1 ? m : 2 * half + 1;
    for (int32_t i = 0; i < m; i++) {
        int32_t a0 = i - half;
        a0 = a0 < 0 ? 0 : (a0 > m - w ? m - w : a0);
        double sx = 0.0, sxx = 0.0;
        Cd sy(0.0, 0.0), sxy(0.0, 0.0);
        for (int32_t j = 0; j < w; j++) {
            const double x = static_cast<double>(m_pos[a0 + j] - m_pos[i]);
            const Cd y = m_q[a0 + j];
            sx += x;
            sxx += x * x;
            sy += y;
            sxy += x * y;
        }
        const double den = w * sxx - sx * sx;
        if (den > 0.0) {
            m_a[i] = (sy * sxx - sx * sxy) / den;
            if (want_h)
                m_h[i] = sxx / den;   // x = 0 at the pilot itself: its weight in the intercept
        } else {
            m_a[i] = sy / static_cast<double>(w);
            if (want_h)
                m_h[i] = 1.0 / w;
        }
    }
}

// amplitude and unwrapped phase of m_a at the pilots, and the gain there (amplitude floored, phase = rho pos + phase).
void PilotTracker::expand_pilots(double rho) {
    const int32_t m = m_count;
    unwrap_angles(m_a, m, m_phase);   // EQ_PHASE_UNWRAP
    for (int32_t i = 0; i < m; i++) {
        const double amp = magnitude(m_a[i]);
        m_amp[i] = amp;
        const double floored = amp < TRACK_AMPLITUDE_FLOOR ? TRACK_AMPLITUDE_FLOOR : amp;
        const double arg = rho * static_cast<double>(m_pos[i]) + m_phase[i];
        m_gp[i] = Cd(floored * std::cos(arg), floored * std::sin(arg));
    }
}

// rx_v1_eq._expand: np.interp of the pilot amplitude and phase at every index (clamped outside the pilots), gain = max(amp, 1e-3) exp(j (rho n + phase)).
// Needs expand_pilots() before.
void PilotTracker::expand_all(double rho, int32_t n_symbols, Span<Cf> gain) {
    const int32_t m = m_count;
    int32_t j = 0;   // pilot j <= n < pilot j + 1
    for (int32_t n = 0; n < n_symbols; n++) {
        while (j + 1 < m && m_pos[j + 1] <= n)
            j++;
        double amp, ph;
        if (n >= m_pos[m - 1]) {
            amp = m_amp[m - 1];
            ph = m_phase[m - 1];
        } else if (n < m_pos[0]) {
            amp = m_amp[0];
            ph = m_phase[0];
        } else if (n == m_pos[j]) {
            amp = m_amp[j];
            ph = m_phase[j];
        } else {
            const double dx = static_cast<double>(m_pos[j + 1] - m_pos[j]);
            const double t = static_cast<double>(n - m_pos[j]);
            amp = (m_amp[j + 1] - m_amp[j]) / dx * t + m_amp[j];   // numpy: slope * (x - xp[j]) + fp[j]
            ph = (m_phase[j + 1] - m_phase[j]) / dx * t + m_phase[j];
        }
        amp = amp < TRACK_AMPLITUDE_FLOOR ? TRACK_AMPLITUDE_FLOOR : amp;
        const double arg = rho * static_cast<double>(n) + ph;
        gain[n] = Cf(static_cast<float>(amp * std::cos(arg)), static_cast<float>(amp * std::sin(arg)));
    }
}

ErrorOr<void> PilotTracker::check_output(int32_t n_symbols, ptrdiff_t gain_size) const {
    // impossible by construction: every caller runs advance() with at least one pilot first (the 14 header pilots; npil = block - n_data >= 1 in the
    // payload, since pilot_block_length always ends with a pilot). fatal and not MODULE_ASSERT: with m_count == 0 the next line reads m_pos[-1]
    if (m_count < 1)
        fatal("PilotTracker: no pilots stored (call advance() first)");
    if (n_symbols <= m_pos[m_count - 1])
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("PilotTracker: %d symbols do not reach the last pilot at %d", n_symbols, m_pos[m_count - 1])};
    // impossible by construction: callers pass gain sliced with the n_symbols they pass (HEADER_BLOCK; block of the payload stage)
    if (gain_size != n_symbols)
        fatal("PilotTracker: gain size differs from n_symbols");
    return {};
}

// ---------------------------------------------------------------- track, track_adaptive, pay_track3

ErrorOr<void> PilotTracker::track(int32_t half, int32_t n_symbols, Span<Cf> gain) {
    if (half < 0)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("PilotTracker::track: half window %d", half)};
    TRY(check_output(n_symbols, gain.size()));
    const double rho = estimate_ramp();
    local_fit(half, false);
    expand_pilots(rho);
    expand_all(rho, n_symbols, gain);
    return {};
}

ErrorOr<void> PilotTracker::track_at_pilots(int32_t half, Span<Cf> gain) {
    if (half < 0)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("PilotTracker::track_at_pilots: half window %d", half)};
    // impossible by construction: ClockGrid::cost runs it only after advance() with npil >= RX_SFO_MIN_PILOTS pilots (the grid is skipped below that).
    // fatal and not MODULE_ASSERT: with no pilot the ramp estimate and the local fit divide by the count and read m_pos[m_count - 1]
    if (m_count < 1)
        fatal("PilotTracker::track_at_pilots: no pilots stored (call advance() first)");
    // impossible by construction: ClockGrid::cost slices gain with npil, the count advance() stored as m_count on the line before
    if (gain.size() != m_count)
        fatal("PilotTracker::track_at_pilots: gain size differs from the pilot count");
    const double rho = estimate_ramp();
    local_fit(half, false);
    expand_pilots(rho);
    for (int32_t i = 0; i < m_count; i++)
        gain[i] = Cf(static_cast<float>(m_gp[i].real()), static_cast<float>(m_gp[i].imag()));
    return {};
}

// loo = mean(e / (1 - h)^2), mean e, mean (1 - h) with e = |q - a|^2 of the last local_fit(half, true).
double PilotTracker::leave_one_out(double& mean_e, double& mean_one_minus_h) const {
    const int32_t m = m_count;
    double sum_loo = 0.0, sum_e = 0.0, sum_h = 0.0;
    for (int32_t i = 0; i < m; i++) {
        const double e = squared_magnitude(m_q[i] - m_a[i]);
        const double one_minus_h = 1.0 - m_h[i];
        sum_loo += e / (one_minus_h * one_minus_h);
        sum_e += e;
        sum_h += one_minus_h;
    }
    mean_e = sum_e / m;
    mean_one_minus_h = sum_h / m;
    return sum_loo / m;
}

ErrorOr<AdaptiveTrack> PilotTracker::track_adaptive(Span<const int32_t> halves, double tol, int32_t n_symbols, Span<Cf> gain) {
    if (halves.size() < 1 || halves.size() > TRACK_MAX_HALVES)
        return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::format("PilotTracker::track_adaptive: %td candidates (1 .. %d)", halves.size(), TRACK_MAX_HALVES)};
    for (ptrdiff_t i = 0; i < halves.size(); i++)
        if (halves[i] < 0 || (i > 0 && halves[i] <= halves[i - 1]))
            return Error{ErrorCode::ARGUMENT_OUT_OF_RANGE, String::from_literal("PilotTracker::track_adaptive: the half windows must be ascending and not negative")};
    TRY(check_output(n_symbols, gain.size()));
    const double rho = estimate_ramp();
    const int32_t count = static_cast<int32_t>(halves.size());
    m_info.n_halves = count;
    double best = 0.0;
    for (int32_t i = 0; i < count; i++) {
        local_fit(halves[i], true);
        double mean_e, mean_h;
        const double loo = leave_one_out(mean_e, mean_h);
        m_info.halves[i] = halves[i];
        m_info.loo[i] = m_count > TRACK_NOISE_MIN_PILOTS ? loo : 0.0;
        if (i == 0 || m_info.loo[i] < best)
            best = m_info.loo[i];
    }
    int32_t chosen = 0;   // the last (longest) candidate within 1 + tol of the smallest error
    for (int32_t i = 0; i < count; i++)
        if (m_info.loo[i] <= best * (1.0 + tol))
            chosen = i;
    local_fit(halves[chosen], true);
    double mean_e, mean_h;
    (void)leave_one_out(mean_e, mean_h);
    AdaptiveTrack result;
    result.half = halves[chosen];
    result.nv = mean_e / mean_h;
    expand_pilots(rho);
    expand_all(rho, n_symbols, gain);
    return result;
}

ErrorOr<PayloadTrack> PilotTracker::payload_track(int32_t half, double nv_train, int32_t n_symbols, Span<Cf> gain) {
    int32_t halves[TRACK_MAX_HALVES];
    int32_t count = 0;
    if (RX_ADAPT_TRACK) {   // [h for h in TRACK_HALVES if h < half] + [half]
        for (std::size_t i = 0; i < RX_TRACK_HALVES_COUNT; i++)
            if (RX_TRACK_HALVES[i] < half)
                halves[count++] = RX_TRACK_HALVES[i];
    }
    halves[count++] = half;
    auto adaptive = TRY(track_adaptive(Span<const int32_t>(halves, count), RX_ADAPT_TOL, n_symbols, gain));
    PayloadTrack result;
    result.half = adaptive.half;
    if (m_count < TRACK_NOISE_MIN_PILOTS) {
        result.nv = nv_train;
        return result;
    }
    double ref_power = 0.0;
    for (int32_t i = 0; i < m_count; i++)
        ref_power += squared_magnitude(to_double(m_ref[i]));
    result.nv = adaptive.nv * (ref_power / m_count);
    return result;
}

// ---------------------------------------------------------------- track_global, header_gain

// rx_v1_eq.track_global without the expansion: the grid search of the ramp rho over linspace(-0.1, 0.1, 2001) on the anchor (x = anchor_pos, value 1, weight
// anchor_weight) and the pilots (x = pos, value r, weight 1), then the complex gain a = sum(wt r exp(-j rho x)) / sum(wt); gain(n) = a exp(j rho n).
// S[k] = sum_i wt_i r_i exp(-j rho_k x_i) is accumulated pilot by pilot (the anchor first, as np.r_[anchor_pos, pos]); the phasor of a pilot is advanced
// along k by a complex multiplication and re-anchored by cos / sin every GRID_ANCHOR steps. The Python code builds the 2001 x (m + 1) matrix of
// exponentials: the same values to about 1e-13, 64 times fewer cos / sin calls. The statistics of the grid go to m_info.
void PilotTracker::global_fit(double anchor_pos, double anchor_weight, double& rho_out, Cd& a_out) {
    const int32_t m = m_count;
    const Span<Cd> sums = m_grid;
    const double step = (2.0 * TRACK_GLOBAL_SPAN) / (TRACK_GLOBAL_GRID - 1);
    for (int32_t k = 0; k < TRACK_GLOBAL_GRID; k++)
        sums[k] = Cd(0.0, 0.0);
    for (int32_t i = -1; i < m; i++) {
        const double x = i < 0 ? anchor_pos : static_cast<double>(m_pos[i]);
        const Cd w = i < 0 ? Cd(anchor_weight, 0.0) : m_r[i];
        const Cd step_phasor(std::cos(step * x), -std::sin(step * x));
        Cd phasor(1.0, 0.0);
        for (int32_t k = 0; k < TRACK_GLOBAL_GRID; k++) {
            if (k % GRID_ANCHOR == 0) {
                const double rho_k = k * step + (-TRACK_GLOBAL_SPAN);
                phasor = Cd(std::cos(rho_k * x), -std::sin(rho_k * x));
            }
            sums[k] += w * phasor;
            phasor = phasor * step_phasor;
        }
    }
    int32_t kbest = 0;
    double peak = magnitude(sums[0]);
    for (int32_t k = 1; k < TRACK_GLOBAL_GRID; k++) {
        const double v = magnitude(sums[k]);
        if (v > peak) {   // the first maximum
            peak = v;
            kbest = k;
        }
    }
    double runner = 0.0;
    for (int32_t k = 0; k < TRACK_GLOBAL_GRID; k++) {
        const double v = magnitude(sums[k]);
        if (k != kbest && v > runner)
            runner = v;
    }
    if (peak > 0.0 && (peak - runner) / peak < m_margins.global)
        m_margins.global = (peak - runner) / peak;
    m_info.grid_bin = kbest;
    m_info.grid_peak = peak;
    m_info.grid_runner_up = runner;
    const double rho = (kbest == TRACK_GLOBAL_GRID - 1) ? TRACK_GLOBAL_SPAN : kbest * step + (-TRACK_GLOBAL_SPAN);   // linspace sets the last value to stop
    Cd total(0.0, 0.0);
    double weight = 0.0;
    for (int32_t i = -1; i < m; i++) {
        const double x = i < 0 ? anchor_pos : static_cast<double>(m_pos[i]);
        const Cd w = i < 0 ? Cd(anchor_weight, 0.0) : m_r[i];
        total += w * Cd(std::cos(rho * x), -std::sin(rho * x));
        weight += i < 0 ? anchor_weight : 1.0;
    }
    rho_out = rho;
    a_out = total / weight;
}

ErrorOr<void> PilotTracker::track_global(double anchor_pos, double anchor_weight, int32_t n_symbols, Span<Cf> gain) {
    TRY(check_output(n_symbols, gain.size()));
    double rho;
    Cd a;
    global_fit(anchor_pos, anchor_weight, rho, a);
    m_info.rho = rho;
    for (int32_t n = 0; n < n_symbols; n++) {
        const double arg = rho * static_cast<double>(n);
        const Cd g = a * Cd(std::cos(arg), std::sin(arg));
        gain[n] = Cf(static_cast<float>(g.real()), static_cast<float>(g.imag()));
    }
    return {};
}

double PilotTracker::pilot_noise(Span<const Cf> gain_at_pilots, int32_t half, double fallback) const {
    const int32_t m = m_count;
    if (m < TRACK_NOISE_MIN_PILOTS)
        return fallback;
    MODULE_ASSERT(gain_at_pilots.size() == m, "pilot_noise: one gain per pilot");
    const int64_t w2 = 2 * static_cast<int64_t>(half) + 1;
    const double w = static_cast<double>(m < w2 ? m : w2);
    double sum = 0.0;
    for (int32_t i = 0; i < m; i++)
        sum += squared_magnitude(divide(to_double(m_z[i]), to_double(gain_at_pilots[i])) - to_double(m_ref[i]));
    const double c = 1.0 - 1.0 / w;
    return sum / m / (c * c);
}

ErrorOr<HeaderTrack> PilotTracker::header_track(double nv_train, int32_t n_symbols, Span<Cf> gain) {
    TRY(check_output(n_symbols, gain.size()));
    const int32_t m = m_count;
    const double anchor_pos = -static_cast<double>(PREAMBLE_LEN + 1) / 2.0;
    double rho_g;
    Cd a_g;
    global_fit(anchor_pos, static_cast<double>(PREAMBLE_LEN), rho_g, a_g);
    // vg: pilot_noise(z / g, pil, ref, 1e9, nv_train) with the static gain; the fallback 1e9 below 6 pilots
    double vg = 1e9;
    if (m >= TRACK_NOISE_MIN_PILOTS) {
        double sum = 0.0;
        for (int32_t i = 0; i < m; i++) {
            const double arg = rho_g * static_cast<double>(m_pos[i]);
            const Cd g = a_g * Cd(std::cos(arg), std::sin(arg));
            sum += squared_magnitude(divide(to_double(m_z[i]), g) - to_double(m_ref[i]));
        }
        const double c = 1.0 - 1.0 / m;   // the window is min(m, 2e9 + 1) = m
        vg = sum / m / (c * c);
    }
    // vl: the local regression of RX_HDR_HALF pilots on the same pilots
    const double rho_l = estimate_ramp();
    local_fit(RX_HDR_HALF, false);
    expand_pilots(rho_l);
    double sum = 0.0;
    for (int32_t i = 0; i < m; i++)
        sum += squared_magnitude(divide(to_double(m_z[i]), m_gp[i]) - to_double(m_ref[i]));
    const int32_t w = m < 2 * RX_HDR_HALF + 1 ? m : 2 * RX_HDR_HALF + 1;
    const double cl = 1.0 - 1.0 / w;
    const double vl = sum / m / (cl * cl);
    HeaderTrack result;
    result.vg = vg;
    result.vl = vl;
    result.local = RX_HDR_DOPPLER && vl < RX_HDR_LOCAL_RATIO * vg;
    m_info.rho = result.local ? rho_l : rho_g;
    double noise_sum = 0.0;   // NV_RAW: mean |z - g ref|^2 over the pilots with the chosen gain
    for (int32_t i = 0; i < m; i++) {
        Cd g = m_gp[i];
        if (!result.local) {
            const double arg = rho_g * static_cast<double>(m_pos[i]);
            g = a_g * Cd(std::cos(arg), std::sin(arg));
        }
        noise_sum += squared_magnitude(to_double(m_z[i]) - g * to_double(m_ref[i]));
    }
    if (m < TRACK_NOISE_MIN_PILOTS) {
        result.nv = nv_train;
    } else if (RX_NV_RAW) {
        const double c = 1.0 - 1.0 / m;
        result.nv = noise_sum / m / (c * c);
    } else {   // pilot_noise(z / g, ...): the normalised pilot errors
        double normalised = 0.0;
        for (int32_t i = 0; i < m; i++) {
            Cd g = m_gp[i];
            if (!result.local) {
                const double arg = rho_g * static_cast<double>(m_pos[i]);
                g = a_g * Cd(std::cos(arg), std::sin(arg));
            }
            normalised += squared_magnitude(divide(to_double(m_z[i]), g) - to_double(m_ref[i]));
        }
        const double c = 1.0 - 1.0 / m;
        result.nv = normalised / m / (c * c);
    }
    if (result.local) {
        expand_all(rho_l, n_symbols, gain);
    } else {
        for (int32_t n = 0; n < n_symbols; n++) {
            const double arg = rho_g * static_cast<double>(n);
            const Cd g = a_g * Cd(std::cos(arg), std::sin(arg));
            gain[n] = Cf(static_cast<float>(g.real()), static_cast<float>(g.imag()));
        }
    }
    return result;
}

}  // namespace modem
