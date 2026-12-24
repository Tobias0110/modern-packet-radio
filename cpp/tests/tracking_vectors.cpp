// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// kind "tracking" of cpp/tests/vectors/tracking.json (tools/gen_cpp_tracking_vectors.py, task 0075 item 3b stage 15). Test code only.
#include "tracking_vectors.h"

#include <cmath>
#include <complex>
#include <cstdio>
#include <cstring>

#include "../tools/tie_rule.h"
#include "base/buffer.h"
#include "modem_constants.h"
#include "rx/tracking.h"
#include "test_framework.h"

using namespace test_framework;

namespace modem_test {

using modem::Buffer;
using modem::PilotTracker;
using modem::Span;
typedef std::complex<float> Cf;
typedef std::complex<double> Cd;

namespace {

const double GAIN_BOUND = 1e-5;    // relative to |g| at the stored symbols
const double VALUE_BOUND = 1e-5;   // noise variances, leave-one-out errors, rho (relative)

struct Worst {
    double gain_plain = 0, gain_adaptive = 0, gain_global = 0, gain_header = 0, gain_stored = 0;
    double nv = 0, loo = 0, rho = 0, vg_vl = 0, nv_stored = 0, rho_stored = 0;
    long cases = 0, header_cases = 0, payload_cases = 0, generated_cases = 0, stored_cases = 0, skipped_after_tie = 0, split_runs = 0, split_mismatches = 0;
    long local_chosen = 0, static_chosen = 0;
    modem_tool::TrackingTies ties;
};

double rel(double a, double b) {
    const double m = std::fmax(std::fabs(a), std::fabs(b));
    return m > 0.0 ? std::fabs(a - b) / m : 0.0;
}

Cd pair_at(const JsonValue& list, int32_t i) {
    const JsonValue p = list.at(i);
    return Cd(p.at(0).as_number(), p.at(1).as_number());
}

Cd flat_at(const JsonValue& list, int32_t i) { return Cd(list.at(2 * i).as_number(), list.at(2 * i + 1).as_number()); }

Cd to_cd(Cf v) { return Cd(v.real(), v.imag()); }

// the pilots of a case
struct Pilots {
    Pilots(int32_t pilots, int32_t symbols)
        : pos(assert_ok("Buffer for the pilot positions", Buffer<int32_t>::create(pilots))), z(assert_ok("Buffer for the received pilots", Buffer<Cf>::create(pilots))),
          ref(assert_ok("Buffer for the reference pilots", Buffer<Cf>::create(pilots))), n(symbols),
          m(pilots) {}
    Buffer<int32_t> pos;
    Buffer<Cf> z, ref;
    int32_t n;       // symbols of the burst
    int32_t m;       // pilots
};

// sounder/frame_v1.py pilot_mask(n_data, spacing): a pilot before data 0, spacing - 1, ... and one closing pilot
int32_t layout_pilots(int32_t n_data, int32_t spacing) { return (n_data + spacing - 2) / (spacing - 1) + 1; }

void layout_positions(int32_t spacing, Pilots& p) {
    for (int32_t i = 0; i + 1 < p.m; i++)
        p.pos[i] = i * spacing;
    p.pos[p.m - 1] = p.n - 1;
}

void make_ref(const JsonValue& c, Pilots& p) {
    const String signs = c.get("signs").as_string();
    expect_equals("one stored sign per pilot", p.m, signs.length());
    const float re = static_cast<float>(c.get("ref_re").as_number()), im = static_cast<float>(c.get("ref_im").as_number());
    for (int32_t i = 0; i < p.m && i < signs.length(); i++)
        p.ref[i] = signs.chars()[i] == '+' ? Cf(re, im) : Cf(-re, -im);
}

// xorshift32 stream of tools/gen_cpp_rx_vectors.py xorshift_values (two draws per pilot)
void fill_generated(const JsonValue& c, Pilots& p) {
    uint32_t s = static_cast<uint32_t>(c.get("seed").as_int());
    auto draw = [&s]() {
        s ^= s << 13;
        s ^= s >> 17;
        s ^= s << 5;
        return static_cast<double>(static_cast<float>(static_cast<double>(static_cast<int32_t>(s)) / 2147483648.0));
    };
    const double sigma = c.get("sigma").as_number(), rho_c = c.get("rho_c").as_number(), fd = c.get("fd").as_number(), depth = c.get("depth").as_number(),
                 phi = c.get("phi").as_number();
    const Cd g0(c.get("g0_re").as_number(), c.get("g0_im").as_number());
    const double w = 2.0 * 3.14159265358979323846 * fd / 28300.0;
    const double ref_abs = std::hypot(static_cast<double>(p.ref[0].real()), static_cast<double>(p.ref[0].imag()));
    for (int32_t i = 0; i < p.m; i++) {
        const double t = static_cast<double>(p.pos[i]);
        const Cd e1(std::cos(rho_c * t), std::sin(rho_c * t));
        const Cd e2(std::cos(w * t + phi), std::sin(w * t + phi));
        const Cd g = g0 * e1 * (Cd(1.0, 0.0) + depth * e2);
        const double u0 = draw(), u1 = draw();
        const Cd zp = g * to_cd(p.ref[i]) + Cd(sigma * u0, sigma * u1) * ref_abs;
        p.z[i] = Cf(static_cast<float>(zp.real()), static_cast<float>(zp.imag()));
    }
}

void fill_hex(const JsonValue& c, Pilots& p) {
    const Buffer<uint8_t> bytes = assert_ok("hex string z_hex of the case", hex_to_bytes(c.get("z_hex").as_string()));
    if (bytes.size() == static_cast<ptrdiff_t>(p.m) * 8)
        memcpy(p.z.data(), bytes.data(), static_cast<size_t>(p.m) * 8);
    else
        expect_true("z_hex holds 8 bytes per pilot", false);
}

// the pilots of a real burst read from its file (symbols over the whole block)
void fill_file(const JsonValue& c, Pilots& p) {
    const Buffer<Cf> all = assert_ok("read the symbols of the real burst", read_cf32(c.get("z_file").as_string().chars()));
    if (all.size() != p.n) {
        expect_true("the symbol file holds the symbols of the burst", false);
        return;
    }
    for (int32_t i = 0; i < p.m; i++)
        p.z[i] = all[p.pos[i]];
}

ErrorOr<void> load(PilotTracker& t, const Pilots& p, int32_t block) {   // block: pilots per advance call (0: all at once)
    t.reset();
    uint32_t s = 2463534242u;
    int32_t i = 0;
    while (i < p.m) {
        int32_t len = block > 0 ? block : p.m;
        if (block < 0) {   // random split
            s ^= s << 13;
            s ^= s >> 17;
            s ^= s << 5;
            len = 1 + static_cast<int32_t>(s % 40u);
        }
        len = len > p.m - i ? p.m - i : len;
        auto ok = t.advance(Span<const int32_t>(p.pos.data() + i, len), Span<const Cf>(p.z.data() + i, len), Span<const Cf>(p.ref.data() + i, len));
        if (ok.is_error())
            return ok.release_error();
        i += len;
    }
    return {};
}

// max over the stored symbols of |got - want| / |want|
double gain_error(const Buffer<Cf>& g, const JsonValue& rows, const JsonValue& values) {
    double worst = 0.0;
    for (int32_t k = 0; k < rows.count(); k++) {
        const Cd want = flat_at(values, k);
        const Cd got = to_cd(g[rows.at(k).as_int()]);
        worst = std::fmax(worst, std::abs(got - want) / std::abs(want));
    }
    return worst;
}

bool same_bits(const Buffer<Cf>& a, const Buffer<Cf>& b) { return a.size() == b.size() && memcmp(a.data(), b.data(), static_cast<size_t>(a.size()) * sizeof(Cf)) == 0; }

struct Outputs {   // everything the result methods give for one load of the pilots
    explicit Outputs(int32_t n)
        : plain(assert_ok("Buffer for the plain track", Buffer<Cf>::create(n))), adaptive(assert_ok("Buffer for the adaptive track", Buffer<Cf>::create(n))),
          global(assert_ok("Buffer for the global track", Buffer<Cf>::create(n))),
          info_ramp(), info_adaptive(), info_global() {}
    Buffer<Cf> plain, adaptive, global;
    modem::PayloadTrack payload{0, 0.0};
    modem::HeaderTrack head{false, 0.0, 0.0, 0.0};
    modem::TrackInfo info_ramp, info_adaptive, info_global;
};

}  // namespace

namespace {

// Runs the result methods that the case needs; `kind` header: header_track + track(2) + track_global; payload: payload_track + track(4) + track_global.
bool run_methods(PilotTracker& t, const Pilots& p, bool header, bool with_global, double nv_train, int32_t half_in, Outputs& o) {
    auto a = t.track(header ? RX_HDR_HALF : 4, p.n, o.plain.span());
    assert_no_error("track", a);
    o.info_ramp = t.info();
    if (header) {
        auto h = t.header_track(nv_train, p.n, o.adaptive.span());
        assert_no_error("header_track", h);
        o.head = h.value();
        o.info_adaptive = t.info();
    } else {
        auto h = t.payload_track(half_in, nv_train, p.n, o.adaptive.span());
        assert_no_error("payload_track", h);
        o.payload = h.value();
        o.info_adaptive = t.info();
    }
    if (with_global) {
        auto g = t.track_global(header ? -static_cast<double>(PREAMBLE_LEN + 1) / 2.0 : -33.0, header ? static_cast<double>(PREAMBLE_LEN) : 36.0, p.n,
                                o.global.span());
        assert_no_error("track_global", g);
        o.info_global = t.info();
    }
    return true;
}

void check_case(PilotTracker& t, const JsonValue& c, bool header, bool from_file, Worst& w, const char* path) {
    const String name = c.get("name").as_string();
    const int32_t spacing = static_cast<int32_t>(c.get("spacing").as_int());
    Pilots p(layout_pilots(static_cast<int32_t>(c.get("n_data").as_int()), spacing), static_cast<int32_t>(c.get("n").as_int()));
    layout_positions(spacing, p);
    make_ref(c, p);
    if (from_file)
        fill_file(c, p);
    else if (c.get("generated").is_valid())
        fill_generated(c, p);
    else
        fill_hex(c, p);
    const bool with_global = header || c.get("global_bin").is_valid();
    const double nv_train = c.get("nv_train").as_number();
    const int32_t half_in = header ? 0 : static_cast<int32_t>(c.get("half_in").as_int());
    expect_no_error("loading the pilots in one call", load(t, p, 0));
    expect_equals("number of pilots loaded", p.m, t.count());
    Outputs o(p.n);
    if (!run_methods(t, p, header, with_global, nv_train, half_in, o))
        return;
    w.cases++;
    const JsonValue rows = c.get("rows");

    // ramp
    const int32_t py_bin = static_cast<int32_t>(c.get("ramp_bin").as_int());
    bool ramp_tie = false;
    if (o.info_ramp.ramp_bin != py_bin) {
        const double x_cpp = t.ramp_magnitude(o.info_ramp.ramp_bin), x_py = t.ramp_magnitude(py_bin);
        // the spectrum belongs to the last estimate_ramp call (payload_track / header_track did one after track): same data, same spectrum
        ramp_tie = py_bin >= 0 && o.info_ramp.ramp_bin >= 0 && modem_tool::classify_ramp_argmax(x_cpp, x_py, w.ties);
        if (!ramp_tie) {
            fprintf(stderr, "  FAIL %s: ramp bin C++ %d, Python %d (X %.9g / %.9g)\n", name.chars(), o.info_ramp.ramp_bin, py_bin, x_cpp, x_py);
            expect_true("the ramp bin differs from Python and is no tie", false);
        }
    }
    expect_equals("FFT length of the ramp estimate", c.get("ramp_nfft").as_int(), o.info_ramp.ramp_nfft);
    if (!ramp_tie) {
        const double want = c.get("rho").as_number();
        const double e = std::fabs(o.info_ramp.rho - want) / (std::fabs(want) > 1e-3 ? std::fabs(want) : 1e-3);
        expect_true("rho agrees with the Python rho within the bound", e <= VALUE_BOUND);
        w.rho = std::fmax(w.rho, e);
    }
    if (ramp_tie) {
        w.skipped_after_tie++;
        return;
    }

    if (header) {
        w.header_cases++;
        const bool want_local = c.get("local").as_bool();
        const double vg = c.get("vg").as_number(), vl = c.get("vl").as_number();
        bool tie = false;
        if (o.head.local != want_local) {
            tie = modem_tool::classify_static_local(o.head.vl, o.head.vg, RX_HDR_LOCAL_RATIO, w.ties);
            if (!tie) {
                fprintf(stderr, "  FAIL %s: static / local decision C++ %d, Python %d (vl %.9g vg %.9g ratio %.9g)\n", name.chars(), o.head.local, want_local, o.head.vl,
                        o.head.vg, o.head.vl / o.head.vg);
                expect_true("the static / local decision differs from Python and is no tie", false);
            }
        }
        expect_true("global noise estimate vg agrees with the Python value within the bound", rel(o.head.vg, vg) <= VALUE_BOUND);
        expect_true("local noise estimate vl agrees with the Python value within the bound", rel(o.head.vl, vl) <= VALUE_BOUND);
        w.vg_vl = std::fmax(w.vg_vl, std::fmax(rel(o.head.vg, vg), rel(o.head.vl, vl)));
        if (o.head.local)
            w.local_chosen++;
        else
            w.static_chosen++;
        const double e_plain = gain_error(o.plain, rows, c.get("local_gain"));
        const double e_global = gain_error(o.global, rows, c.get("global_gain"));
        expect_true("plain gain agrees with the Python gain within the bound (relative to |g|)", e_plain <= GAIN_BOUND);
        expect_true("global gain agrees with the Python gain within the bound (relative to |g|)", e_global <= GAIN_BOUND);
        w.gain_plain = std::fmax(w.gain_plain, e_plain);
        w.gain_global = std::fmax(w.gain_global, e_global);
        if (tie) {
            w.skipped_after_tie++;
        } else {
            expect_true("noise variance of the header agrees with the Python value within the bound", rel(o.head.nv, c.get("nv").as_number()) <= VALUE_BOUND);
            w.nv = std::fmax(w.nv, rel(o.head.nv, c.get("nv").as_number()));
            const double e = gain_error(o.adaptive, rows, c.get("gain"));
            expect_true("gain agrees with the Python gain within the bound (relative to |g|)", e <= GAIN_BOUND);
            w.gain_header = std::fmax(w.gain_header, e);
        }
    } else {
        w.payload_cases++;
        if (c.get("generated").is_valid())
            w.generated_cases++;
        // leave-one-out errors of the candidates
        const JsonValue halves = c.get("halves"), loo = c.get("loo");
        expect_equals("number of candidate half windows", halves.count(), o.info_adaptive.n_halves);
        double loo_cpp[modem::TRACK_MAX_HALVES];
        for (int32_t i = 0; i < o.info_adaptive.n_halves && i < halves.count(); i++) {
            expect_equals("candidate half window i", halves.at(i).as_int(), o.info_adaptive.halves[i]);
            loo_cpp[i] = o.info_adaptive.loo[i];
            const double want = loo.at(i).as_number();
            expect_true("leave-one-out error of the candidate agrees with the Python value within the bound", rel(loo_cpp[i], want) <= VALUE_BOUND);
            w.loo = std::fmax(w.loo, rel(loo_cpp[i], want));
        }
        const int32_t py_half = static_cast<int32_t>(c.get("adaptive_half").as_int());
        bool tie = false;
        if (o.payload.half != py_half) {
            int32_t ic = 0, ip = 0;
            for (int32_t i = 0; i < halves.count(); i++) {
                ic = o.payload.half == halves.at(i).as_int() ? i : ic;
                ip = py_half == halves.at(i).as_int() ? i : ip;
            }
            tie = modem_tool::classify_half_window(Span<const double>(loo_cpp, halves.count()), ic, ip, RX_ADAPT_TOL, w.ties);
            if (!tie) {
                fprintf(stderr, "  FAIL %s: half window C++ %d, Python %d\n", name.chars(), o.payload.half, py_half);
                expect_true("the half window differs from Python and is no tie", false);
            }
        }
        const double e_plain = gain_error(o.plain, rows, c.get("plain_gain"));
        expect_true("plain gain agrees with the Python gain within the bound (relative to |g|)", e_plain <= GAIN_BOUND);
        w.gain_plain = std::fmax(w.gain_plain, e_plain);
        if (tie) {
            w.skipped_after_tie++;
        } else {
            const double want_nv = c.get("adaptive_nv").as_number();
            expect_true("noise variance of the payload agrees with the Python value within the bound", rel(o.payload.nv, want_nv) <= VALUE_BOUND);
            w.nv = std::fmax(w.nv, rel(o.payload.nv, want_nv));
            const double e = gain_error(o.adaptive, rows, c.get("adaptive_gain"));
            expect_true("gain agrees with the Python gain within the bound (relative to |g|)", e <= GAIN_BOUND);
            w.gain_adaptive = std::fmax(w.gain_adaptive, e);
        }
        if (with_global) {
            const int32_t py_g = static_cast<int32_t>(c.get("global_bin").as_int());
            bool gtie = false;
            if (o.info_global.grid_bin != py_g) {
                gtie = modem_tool::classify_global_argmax(o.info_global.grid_peak, o.info_global.grid_runner_up, w.ties);
                if (!gtie) {
                    fprintf(stderr, "  FAIL %s: grid bin C++ %d, Python %d\n", name.chars(), o.info_global.grid_bin, py_g);
                    expect_true("the grid bin differs from Python and is no tie", false);
                }
            }
            if (!gtie) {
                const double e = gain_error(o.global, rows, c.get("global_gain"));
                expect_true("gain agrees with the Python gain within the bound (relative to |g|)", e <= GAIN_BOUND);
                w.gain_global = std::fmax(w.gain_global, e);
            }
        }
    }
    // the same pilots in other blocks: bit-identical results; track_at_pilots equals track at the pilot positions
    for (int32_t mode = 0; mode < 2; mode++) {
        expect_no_error("loading the pilots in blocks of 1 pilot or random blocks", load(t, p, mode == 0 ? 1 : -1));
        Outputs o2(p.n);
        if (!run_methods(t, p, header, with_global, nv_train, half_in, o2))
            continue;
        w.split_runs++;
        const bool same = same_bits(o.plain, o2.plain) && same_bits(o.adaptive, o2.adaptive) && same_bits(o.global, o2.global) && o.head.local == o2.head.local &&
                          o.head.vg == o2.head.vg && o.head.vl == o2.head.vl && o.head.nv == o2.head.nv && o.payload.half == o2.payload.half && o.payload.nv == o2.payload.nv &&
                          o.info_ramp.rho == o2.info_ramp.rho;
        if (!same) {
            w.split_mismatches++;
            fprintf(stderr, "  FAIL %s: results differ with %s blocks\n", name.chars(), mode == 0 ? "1-pilot" : "random");
        }
        expect_true("results with other blocks are bit-identical to the one-call results", same);
    }
    expect_no_error("loading the pilots in one call", load(t, p, 0));
    Buffer<Cf> at_pil = assert_ok("Buffer for the gain at the pilots", Buffer<Cf>::create(p.m));
    expect_true("track_at_pilots succeeds", t.track_at_pilots(header ? RX_HDR_HALF : 4, at_pil.span()).has_value());
    for (int32_t i = 0; i < p.m; i++)
        expect_true("track_at_pilots equals track at the pilot positions", at_pil[i] == o.plain[p.pos[i]]);
    // pilot_noise on the tracked gain: consistent with the definition (half = 1e9 -> the window is all pilots)
    if (p.m >= modem::TRACK_NOISE_MIN_PILOTS) {
        const double v = t.pilot_noise(at_pil.const_span(), 2, 1e9);
        const double v_slow = t.pilot_noise(at_pil.const_span(), 1000000000, 1e9);
        expect_true("the pilot noise of the tracked gain is positive for both windows", v > 0.0 && v_slow > 0.0);
    } else {
        expect_near("with too few pilots the pilot noise is the default value", 0.25, t.pilot_noise(at_pil.const_span(), 2, 0.25), 0.0);
    }
    (void)path;
}

// rx_stages.json keys `track` (slow, wrap) and `half_window`
void check_stored(PilotTracker& t, const JsonValue& root, Worst& w) {
    const JsonValue tr = root.get("track");
    const char* names[2] = {"slow", "wrap"};
    for (int32_t k = 0; k < 2; k++) {
        const JsonValue c = tr.get(names[k]);
        assert_true("the stored stage vectors have the track case", c.is_valid());
        const int32_t n = static_cast<int32_t>(c.get("n").as_int());
        const JsonValue pi = c.get("pilot_indices"), refj = c.get("ref"), zj = c.get("z_at_pilots");
        Pilots p(pi.count(), n);
        for (int32_t i = 0; i < p.m; i++) {
            p.pos[i] = static_cast<int32_t>(pi.at(i).as_int());
            const Cd z = pair_at(zj, i), r = pair_at(refj, i);
            p.z[i] = Cf(static_cast<float>(z.real()), static_cast<float>(z.imag()));
            p.ref[i] = Cf(static_cast<float>(r.real()), static_cast<float>(r.imag()));
        }
        expect_no_error("loading the pilots in one call", load(t, p, 0));
        Buffer<Cf> g = assert_ok("Buffer for the gain", Buffer<Cf>::create(n));
        // track(half = 4): the stored values are in double from double inputs: the bound allows for the float32 rounding of the inputs
        expect_true("track with half window 4 succeeds", t.track(4, n, g.span()).has_value());
        double worst = 0.0;
        const JsonValue t4 = c.get("track_half4");
        for (int32_t i = 0; i < n; i++)
            worst = std::fmax(worst, std::abs(to_cd(g[i]) - pair_at(t4, i)) / std::abs(pair_at(t4, i)));
        expect_true("gain of track(4) agrees with the stored gain within the bound (relative to |g|)", worst <= GAIN_BOUND);
        w.gain_stored = std::fmax(w.gain_stored, worst);
        // track_adaptive with the stored candidates and tolerance
        const JsonValue ad = c.get("adaptive");
        const JsonValue hj = ad.get("halves");
        int32_t halves[modem::TRACK_MAX_HALVES];
        for (int32_t i = 0; i < hj.count(); i++)
            halves[i] = static_cast<int32_t>(hj.at(i).as_int());
        auto r = t.track_adaptive(Span<const int32_t>(halves, hj.count()), ad.get("tol").as_number(), n, g.span());
        assert_no_error("track_adaptive", r);
        {
            expect_equals("adaptive half window", ad.get("half").as_int(), r.value().half);
            expect_true("noise variance of track_adaptive agrees with the stored value within the bound", rel(r.value().nv, ad.get("nv").as_number()) <= VALUE_BOUND);
            w.nv_stored = std::fmax(w.nv_stored, rel(r.value().nv, ad.get("nv").as_number()));
            double e = 0.0;
            for (int32_t i = 0; i < n; i++)
                e = std::fmax(e, std::abs(to_cd(g[i]) - pair_at(ad.get("gain"), i)) / std::abs(pair_at(ad.get("gain"), i)));
            expect_true("gain of track_adaptive agrees with the stored gain within the bound (relative to |g|)", e <= GAIN_BOUND);
            w.gain_stored = std::fmax(w.gain_stored, e);
        }
        // track_global with the stored anchor
        const JsonValue gl = c.get("global");
        expect_true("track_global with the stored anchor succeeds", t.track_global(gl.get("anchor_pos").as_number(), gl.get("anchor_weight").as_number(), n, g.span()).has_value());
        double e = 0.0;
        for (int32_t i = 0; i < n; i++)
            e = std::fmax(e, std::abs(to_cd(g[i]) - pair_at(gl.get("gain"), i)) / std::abs(pair_at(gl.get("gain"), i)));
        expect_true("gain agrees with the Python gain within the bound (relative to |g|)", e <= GAIN_BOUND);
        w.gain_stored = std::fmax(w.gain_stored, e);
        w.stored_cases++;
    }
    const JsonValue hw = root.get("half_window");
    for (int32_t i = 0; i < hw.count(); i++) {
        const int32_t sps = atoi(hw.member_key(i).chars());
        expect_equals("half window of the samples per symbol", hw.member_value(i).as_int(), modem::track_half_window(sps));
    }
    expect_true("the stored half windows cover the three symbol rates", hw.count() == 3);
}

}  // namespace

void check_tracking(const JsonValue& root, const char* path) {
    Worst w;
    PilotTracker t = assert_ok("PilotTracker", PilotTracker::create(9100));
    {
        const JsonDocument d = assert_ok("parse sim/vectors/stages/rx_stages.json", JsonDocument::parse_file("sim/vectors/stages/rx_stages.json"));
        check_stored(t, d.root(), w);
    }
    const JsonValue cases = root.get("cases");
    for (int32_t i = 0; i < cases.count(); i++) {
        const JsonValue c = cases.at(i);
        check_case(t, c, c.get("kind").as_string().equals(String::from_literal("header")), false, w, path);
    }
    const JsonValue real = root.get("stored_bursts");
    for (int32_t i = 0; i < real.count(); i++) {
        const JsonValue c = real.at(i);
        check_case(t, c, c.get("kind").as_string().equals(String::from_literal("header")), true, w, path);
    }
    // the rule itself: a tie is counted, a clear difference is a FAIL
    {
        modem_tool::TrackingTies ties;
        expect_true("a ramp bin within the relative bound is a tie", modem_tool::classify_ramp_argmax(1.0, 1.0 + 1e-9, ties));
        expect_true("a ramp bin outside the bound is a failure", !modem_tool::classify_ramp_argmax(1.0, 1.001, ties));
        expect_true("a static / local ratio at the threshold is a tie", modem_tool::classify_static_local(0.8 * (1.0 + 1e-9), 1.0, 0.8, ties));
        expect_true("a static / local ratio away from the threshold is a failure", !modem_tool::classify_static_local(0.79, 1.0, 0.8, ties));
        const double loo[3] = {1.0, 1.1 * (1.0 + 1e-9), 3.0};
        expect_true("two half windows within the tolerance edge are a tie", modem_tool::classify_half_window(Span<const double>(loo, 3), 0, 1, 0.1, ties));
        const double loo2[3] = {1.0, 1.2, 3.0};
        expect_true("two half windows away from the tolerance edge are a failure", !modem_tool::classify_half_window(Span<const double>(loo2, 3), 0, 1, 0.1, ties));
        expect_true("a global peak and runner-up within the bound are a tie", modem_tool::classify_global_argmax(5.0, 5.0 * (1.0 - 1e-9), ties));
        expect_equals("ramp argmax ties counted by the rule", 1, ties.ramp_argmax.ties);
        expect_equals("ramp argmax failures counted by the rule", 1, ties.ramp_argmax.fails);
        expect_equals("static / local ties counted by the rule", 1, ties.static_local.ties);
        expect_equals("static / local failures counted by the rule", 1, ties.static_local.fails);
        expect_equals("half window ties counted by the rule", 1, ties.half_window.ties);
        expect_equals("half window failures counted by the rule", 1, ties.half_window.fails);
        expect_equals("global argmax ties counted by the rule", 1, ties.global_argmax.ties);
    }
    printf("  %s tracking: %ld cases (%ld header, %ld payload of which %ld generated), %ld stored rx_stages cases, %d real bursts (equaliser outputs of bursts.json);\n"
           "      gain (relative to |g|): plain %.3g, payload adaptive %.3g, header chosen %.3g, global %.3g, rx_stages %.3g; noise %.3g, leave-one-out %.3g, rho %.3g, vg / vl %.3g,"
           " rx_stages nv %.3g; header local %ld static %ld;\n"
           "      block splits: %ld runs (1-pilot and random blocks), %ld not bit-identical; ties (cpp/tools/tie_rule.h): ramp_argmax %ld (max rel %.3g, fails %ld), global_argmax %ld "
           "(%.3g, %ld), half_window %ld (%.3g, %ld), static_local %ld (%.3g, %ld); %ld cases without the dependent values after a tie\n",
           path, w.cases, w.header_cases, w.payload_cases, w.generated_cases, w.stored_cases, static_cast<int>(real.count()), w.gain_plain, w.gain_adaptive, w.gain_header, w.gain_global, w.gain_stored, w.nv,
           w.loo, w.rho, w.vg_vl, w.nv_stored, w.local_chosen, w.static_chosen, w.split_runs, w.split_mismatches, w.ties.ramp_argmax.ties, w.ties.ramp_argmax.max_rel,
           w.ties.ramp_argmax.fails, w.ties.global_argmax.ties, w.ties.global_argmax.max_rel, w.ties.global_argmax.fails, w.ties.half_window.ties, w.ties.half_window.max_rel,
           w.ties.half_window.fails, w.ties.static_local.ties, w.ties.static_local.max_rel, w.ties.static_local.fails, w.skipped_after_tie);
    expect_equals("tie rule failures over the whole file", 0, w.ties.ramp_argmax.fails + w.ties.global_argmax.fails + w.ties.half_window.fails + w.ties.static_local.fails);
    expect_equals("runs with other blocks that differ from the one-call run", 0, w.split_mismatches);
}

}  // namespace modem_test
