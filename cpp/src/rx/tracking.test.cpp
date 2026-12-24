// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Unit tests of the pilot tracker (analysis/rx_v1_eq.py track / track_adaptive / track_global, rx_v1.py header_gain / pay_track3): structure and recovery on synthetic
// channels; the comparison with the Python values is kind "tracking" of tests/vectors.test.cpp (cpp/tests/vectors/tracking.json).
#include "rx/tracking.h"

#include <cmath>

#include "base/buffer.h"
#include "modem_constants.h"
#include "test_framework.h"

using namespace modem;
using namespace test_framework;

namespace {

typedef std::complex<float> Cf;
typedef std::complex<double> Cd;

double uniform(uint32_t& s) {
    s ^= s << 13;
    s ^= s >> 17;
    s ^= s << 5;
    return static_cast<double>(static_cast<int32_t>(s)) / 2147483648.0;
}

// pilots every 16 symbols (pilot_mask layout), BPSK-like reference, gain = exp(j (phase0 + rho t)) amp, noise sigma
struct Burst {
    Burst(int32_t pilots, int32_t symbols)
        : pos(assert_ok("Buffer of the pilot positions", Buffer<int32_t>::create(pilots))), z(assert_ok("Buffer of the received pilots", Buffer<Cf>::create(pilots))),
          ref(assert_ok("Buffer of the reference pilots", Buffer<Cf>::create(pilots))), m(pilots),
          n(symbols) {}
    Buffer<int32_t> pos;
    Buffer<Cf> z, ref;
    int32_t m;
    int32_t n;
};

Burst make_burst(int32_t n_data, double rho, double amp, double sigma, uint32_t seed, double phase0) {
    const int32_t spacing = PILOT_SPACING;
    const int32_t nb = (n_data + spacing - 2) / (spacing - 1);
    Burst b(nb + 1, n_data + nb + 1);
    uint32_t s = seed;
    for (int32_t i = 0; i < b.m; i++) {
        b.pos[i] = i < nb ? i * spacing : b.n - 1;
        const double sign = uniform(s) < 0 ? -1.0 : 1.0;
        const Cd ref(sign * 0.7071, sign * 0.7071);
        b.ref[i] = Cf(static_cast<float>(ref.real()), static_cast<float>(ref.imag()));
        const double t = b.pos[i];
        const Cd g = std::polar(amp, phase0 + rho * t);
        const Cd z = g * ref + Cd(sigma * uniform(s), sigma * uniform(s));
        b.z[i] = Cf(static_cast<float>(z.real()), static_cast<float>(z.imag()));
    }
    return b;
}

void feed(PilotTracker& t, const Burst& b) {
    expect_true("t.advance(Span<const int32_t>(b.pos.data(), b.m), Span<const Cf>(b.z.data(), b.m), Span<const Cf>(b.ref.data(), b.m)).has_value()", t.advance(Span<const int32_t>(b.pos.data(), b.m), Span<const Cf>(b.z.data(), b.m), Span<const Cf>(b.ref.data(), b.m)).has_value());
}

}  // namespace

static TestSuite tracking_suite("Tracking", [](Tester& it) {
    it("the half window of the tracker depends on the pilot spacing and is clamped at 2 and 12", [] {
        expect_equals("track_half_window(8)", 12, track_half_window(8));
        expect_equals("track_half_window(16)", 9, track_half_window(16));
        expect_equals("track_half_window(32)", 4, track_half_window(32));
        expect_equals("track_half_window(1000)", 2, track_half_window(1000));
        expect_equals("track_half_window(1)", 12, track_half_window(1));
    });
    it("a tracker needs a sane capacity and refuses non-increasing positions, a track that does not reach the last pilot and too many pilots", [] {
        expect_true("!PilotTracker::create(0).has_value()", !PilotTracker::create(0).has_value());
        expect_true("!PilotTracker::create(20000).has_value()", !PilotTracker::create(20000).has_value());   // 8 x 19999 > 2^17
        auto made = PilotTracker::create(40);
        assert_true("made.has_value()", made.has_value());
        PilotTracker t = made.release_value();
        const int32_t pos[3] = {0, 16, 16};
        const Cf z[3] = {Cf(1, 0), Cf(1, 0), Cf(1, 0)};
        expect_true("!t.advance(Span<const int32_t>(pos, 3), Span<const Cf>(z, 3), Span<const Cf>(z, 3)).has_value()", !t.advance(Span<const int32_t>(pos, 3), Span<const Cf>(z, 3), Span<const Cf>(z, 3)).has_value());   // not increasing: nothing stored
        expect_equals("no pilot is stored after the refused advance", 0, t.count());
        const Burst b = make_burst(100, 0.0, 1.0, 0.0, 5, 0.3);
        feed(t, b);
        expect_true("a track over b.n - 1 symbols is refused: the last pilot is outside", !t.track(4, b.n - 1, assert_ok("Buffer of b.n - 1 gains", Buffer<Cf>::create(b.n - 1)).span()).has_value());   // the last pilot is outside
        Burst big = make_burst(1000, 0.0, 1.0, 0.0, 6, 0.3);   // 67 pilots: above the capacity of 40
        expect_true("!t.advance(Span<const int32_t>(big.pos.data(), big.m), Span<const Cf>(big.z.data(), big.m), Span<const Cf>(big.ref.data(), big.m)).has_value()", !t.advance(Span<const int32_t>(big.pos.data(), big.m), Span<const Cf>(big.z.data(), big.m), Span<const Cf>(big.ref.data(), big.m)).has_value());
    });
    it("a noiseless static gain with a phase ramp is recovered by the ramp fit, the payload track and the static model", [] {
        // noiseless static gain with a phase ramp: every method recovers it, also across the +-pi wrap (rho large)
        PilotTracker t = assert_ok("PilotTracker of 300 pilots", PilotTracker::create(300));
        const double rhos[5] = {0.0, 0.004, -0.03, 0.19, -0.19};
        for (int32_t k = 0; k < 5; k++) {
            const Burst b = make_burst(2000, rhos[k], 0.9, 0.0, 10 + k, 0.3);
            t.reset();
            feed(t, b);
            Buffer<Cf> g = assert_ok("Buffer g of b.n gains", Buffer<Cf>::create(b.n));
            expect_true("t.track(4, b.n, g.span()).has_value()", t.track(4, b.n, g.span()).has_value());
            expect_near("estimated ramp rate equals the generated one", rhos[k], t.info().rho, 1e-3);
            double worst = 0.0;
            for (int32_t i = 0; i < b.n; i++)
                worst = std::fmax(worst, std::abs(Cd(g[i].real(), g[i].imag()) - std::polar(0.9, 0.3 + rhos[k] * i)));
            expect_true("worst < 2e-3", worst < 2e-3);
            auto pay = t.payload_track(12, 0.5, b.n, g.span());
            assert_true("pay.has_value()", pay.has_value());
            expect_true("pay.value().nv < 1e-6", pay.value().nv < 1e-6);
            // the static model with the anchor: unit gain at -32.5 (the equaliser's training block), so the burst is built consistent with it
            if (std::fabs(rhos[k]) > TRACK_GLOBAL_SPAN)
                continue;   // outside the +-0.1 grid of the static model
            const Burst bg = make_burst(2000, rhos[k], 1.0, 0.0, 20 + k, rhos[k] * 32.5);
            t.reset();
            feed(t, bg);
            expect_true("t.track_global(-(PREAMBLE_LEN + 1) / 2.0, PREAMBLE_LEN, bg.n, g.span()).has_value()", t.track_global(-(PREAMBLE_LEN + 1) / 2.0, PREAMBLE_LEN, bg.n, g.span()).has_value());
            worst = 0.0;
            for (int32_t i = 0; i < bg.n; i++)
                worst = std::fmax(worst, std::abs(Cd(g[i].real(), g[i].imag()) - std::polar(1.0, rhos[k] * (i + 32.5))));
            expect_true("worst < 5e-3", worst < 5e-3);
        }
    });
    it("ramp_rho gives the same carrier offset as the ramp estimate of a result call, and 0 with fewer than 5 pilots (V3b, task 0091)", [] {
        PilotTracker t = assert_ok("PilotTracker of 300 pilots", PilotTracker::create(300));
        const double rhos[4] = {0.0, 0.004, -0.03, 0.19};
        for (int32_t k = 0; k < 4; k++) {
            const Burst b = make_burst(2000, rhos[k], 0.9, 0.0, 10 + k, 0.3);
            t.reset();
            feed(t, b);
            const double rho = t.ramp_rho();
            expect_near("ramp_rho equals the generated ramp", rhos[k], rho, 1e-3);
            Buffer<Cf> g = assert_ok("Buffer g of b.n gains", Buffer<Cf>::create(b.n));
            expect_true("t.track(4, b.n, g.span()).has_value()", t.track(4, b.n, g.span()).has_value());
            expect_true("ramp_rho is the rho of the result call, bit for bit", rho == t.info().rho);
        }
        const Burst four = make_burst(40, 0.01, 1.0, 0.0, 3, 0.3);   // 4 pilots
        t.reset();
        feed(t, four);
        expect_true("fewer than 5 pilots: ramp_rho is 0", t.ramp_rho() == 0.0);
    });
    it("with 4 pilots there is no ramp estimate and with 6 the noise comes from the fit", [] {
        // fewer than 6 pilots: the training residual is the payload noise; 4 pilots or fewer: no ramp estimate
        PilotTracker t = assert_ok("PilotTracker of 20 pilots", PilotTracker::create(20));
        const Burst b = make_burst(40, 0.01, 1.0, 0.0, 3, 0.3);   // 4 pilots
        expect_equals("number of pilots of the burst", 4, b.m);
        feed(t, b);
        Buffer<Cf> g = assert_ok("Buffer g of b.n gains", Buffer<Cf>::create(b.n));
        auto r = t.payload_track(12, 0.123, b.n, g.span());
        assert_true("r.has_value()", r.has_value());
        expect_near("training residual is the payload noise passed in", 0.123, r.value().nv, 0.0);
        expect_equals("t.info().ramp_bin", -1, t.info().ramp_bin);
        expect_near("t.info().rho", 0.0, t.info().rho, 0.0);
        expect_equals("t.info().loo[0]", 0.0, t.info().loo[0]);
        const Burst b6 = make_burst(75, 0.01, 1.0, 0.0, 3, 0.3);   // 6 pilots: noise from the fit
        expect_equals("number of pilots of the burst", 6, b6.m);
        t.reset();
        feed(t, b6);
        Buffer<Cf> g6 = assert_ok("Buffer g6 of b6.n gains", Buffer<Cf>::create(b6.n));
        auto r6 = t.payload_track(12, 0.123, b6.n, g6.span());
        assert_true("r6.has_value()", r6.has_value());
        expect_true("r6.value().nv != 0.123", r6.value().nv != 0.123);
    });
    it("feeding the pilots one at a time gives the same gains and noise as one block", [] {
        // 1-pilot blocks and any split give the same bits as one block
        PilotTracker t = assert_ok("PilotTracker of 400 pilots", PilotTracker::create(400));
        const Burst b = make_burst(5000, 0.002, 1.1, 0.2, 77, 0.3);
        Buffer<Cf> g1 = assert_ok("Buffer g1 of b.n gains", Buffer<Cf>::create(b.n)), g2 = assert_ok("Buffer g2 of b.n gains", Buffer<Cf>::create(b.n));
        feed(t, b);
        auto r1 = t.payload_track(12, 0.1, b.n, g1.span());
        assert_true("r1.has_value()", r1.has_value());
        t.reset();
        for (int32_t i = 0; i < b.m; i++)
            expect_true("t.advance(Span<const int32_t>(b.pos.data() + i, 1), Span<const Cf>(b.z.data() + i, 1), Span<const Cf>(b.ref.data() + i, 1)).has_value()", t.advance(Span<const int32_t>(b.pos.data() + i, 1), Span<const Cf>(b.z.data() + i, 1), Span<const Cf>(b.ref.data() + i, 1)).has_value());
        auto r2 = t.payload_track(12, 0.1, b.n, g2.span());
        assert_true("r2.has_value()", r2.has_value());
        expect_true("memcmp(g1.data(), g2.data(), static_cast<size_t>(b.n) * sizeof(Cf)) == 0", memcmp(g1.data(), g2.data(), static_cast<size_t>(b.n) * sizeof(Cf)) == 0);
        expect_true("r1.value().nv == r2.value().nv && r1.value().half == r2.value().half", r1.value().nv == r2.value().nv && r1.value().half == r2.value().half);
        // the result methods do not change the stored pilots: a second call gives the same bits
        Buffer<Cf> g3 = assert_ok("Buffer g3 of b.n gains", Buffer<Cf>::create(b.n));
        auto r3 = t.payload_track(12, 0.1, b.n, g3.span());
        assert_true("r3.has_value()", r3.has_value());
        expect_true("memcmp(g1.data(), g3.data(), static_cast<size_t>(b.n) * sizeof(Cf)) == 0", memcmp(g1.data(), g3.data(), static_cast<size_t>(b.n) * sizeof(Cf)) == 0);
    });
    it("a header on a clean static channel gets a noise estimate and a wandering phase selects the local regression", [] {
        // header: a clean static channel keeps the static model, a fast drift selects the local regression
        PilotTracker t = assert_ok("PilotTracker of 14 pilots", PilotTracker::create(14));
        const int32_t n_data = HEADER_SYMBOLS;
        {
            const Burst b = make_burst(n_data, 0.0, 1.0, 0.05, 21, 0.3);   // phase 0.3: not what the anchor (gain 1 at the preamble) says: still static + ramp
            expect_equals("number of pilots of the burst", 14, b.m);
            feed(t, b);
            Buffer<Cf> g = assert_ok("Buffer g of b.n gains", Buffer<Cf>::create(b.n));
            auto h = t.header_track(0.01, b.n, g.span());
            assert_true("h.has_value()", h.has_value());
            expect_true("h.value().vl > 0.0 && h.value().vg > 0.0", h.value().vl > 0.0 && h.value().vg > 0.0);
            expect_true("h.value().nv > 0.0", h.value().nv > 0.0);
        }
        {   // a phase that wanders: z = ref * exp(j 3 sin(t / 40)) is not a ramp
            Burst b = make_burst(n_data, 0.0, 1.0, 0.0, 22, 0.3);
            for (int32_t i = 0; i < b.m; i++) {
                const Cd z = Cd(b.ref[i].real(), b.ref[i].imag()) * std::polar(1.0, 0.8 * std::sin(b.pos[i] / 20.0));
                b.z[i] = Cf(static_cast<float>(z.real()), static_cast<float>(z.imag()));
            }
            t.reset();
            feed(t, b);
            Buffer<Cf> g = assert_ok("Buffer g of b.n gains", Buffer<Cf>::create(b.n));
            auto h = t.header_track(0.01, b.n, g.span());
            assert_true("h.has_value()", h.has_value());
            expect_true("h.value().local", h.value().local);
            expect_true("h.value().vl < RX_HDR_LOCAL_RATIO * h.value().vg", h.value().vl < RX_HDR_LOCAL_RATIO * h.value().vg);
        }
    });
    it("a static ramp is also found with the FFT sizes above 4096", [] {
        // the FFT sizes above 4096 (more than 512 pilots) use the scalar kernel: a static ramp is found there too
        PilotTracker t = assert_ok("PilotTracker of 9100 pilots", PilotTracker::create(9100));
        const double rho = 0.0123;
        for (int32_t n_data : {9600, 40000, 120000}) {   // 641, 2667, 8001 pilots: nfft 8192, 32768, 65536
            const Burst b = make_burst(n_data, rho, 1.0, 0.1, 31, 0.3);
            t.reset();
            feed(t, b);
            Buffer<Cf> g = assert_ok("Buffer g of b.n gains", Buffer<Cf>::create(b.n));
            expect_true("t.track(4, b.n, g.span()).has_value()", t.track(4, b.n, g.span()).has_value());
            expect_true("t.info().ramp_nfft > 4096", t.info().ramp_nfft > 4096);
            expect_near("estimated ramp rate equals the generated one", rho, t.info().rho, 1e-5);
        }
    });
    it("normalising by the gain divides the symbols and scales the noise, and a size mismatch aborts", [] {
        Cf z[3] = {Cf(2, 0), Cf(0, 3), Cf(1, 1)}, g[3] = {Cf(2, 0), Cf(0, 1), Cf(0, 2)}, zt[3];
        float nv[3];
        track_normalise(Span<const Cf>(z, 3), Span<const Cf>(g, 3), 0.5, Span<Cf>(zt, 3), Span<float>(nv, 3));
        expect_true("std::abs(zt[0] - Cf(1, 0)) < 1e-6f", std::abs(zt[0] - Cf(1, 0)) < 1e-6f);
        expect_true("std::abs(zt[1] - Cf(3, 0)) < 1e-6f", std::abs(zt[1] - Cf(3, 0)) < 1e-6f);
        expect_true("std::abs(zt[2] - Cf(0.5f, -0.5f)) < 1e-6f", std::abs(zt[2] - Cf(0.5f, -0.5f)) < 1e-6f);
        expect_near("noise variance of symbol 0", 0.125, nv[0], 1e-7);
        expect_near("noise variance of symbol 1", 0.5, nv[1], 1e-7);
        expect_near("noise variance of symbol 2", 0.125, nv[2], 1e-7);
        assert_aborts("track_normalise with 3 symbols and 2 gains", "track_normalise: span sizes differ", [&] { track_normalise(Span<const Cf>(z, 3), Span<const Cf>(g, 2), 0.5, Span<Cf>(zt, 3), Span<float>(nv, 3)); });
    });
    it("margins are empty before a decision, set after it, kept by reset and cleared by clear_margins", [] {
        // margins() (diagnostics of the differential checkers): nothing before a decision, a value in (0, 1) after the ramp spectrum / the static grid argmax, kept by reset()
        // and cleared by clear_margins()
        PilotTracker t = assert_ok("PilotTracker of 40 pilots", PilotTracker::create(40));
        expect_equals("t.margins().ramp", NO_TRACK_MARGIN, t.margins().ramp);
        expect_equals("t.margins().global", NO_TRACK_MARGIN, t.margins().global);
        const Burst b = make_burst(400, 0.01, 1.0, 0.05, 5, 0.3);
        feed(t, b);
        Buffer<Cf> g = assert_ok("Buffer g of b.n gains", Buffer<Cf>::create(b.n));
        expect_true("t.track(4, b.n, g.span()).has_value()", t.track(4, b.n, g.span()).has_value());
        expect_true("t.margins().ramp > 0.0 && t.margins().ramp < 1.0", t.margins().ramp > 0.0 && t.margins().ramp < 1.0);
        expect_equals("t.margins().global", NO_TRACK_MARGIN, t.margins().global);
        expect_true("t.track_global(-1.0, 4.0, b.n, g.span()).has_value()", t.track_global(-1.0, 4.0, b.n, g.span()).has_value());
        expect_true("t.margins().global > 0.0 && t.margins().global < 1.0", t.margins().global > 0.0 && t.margins().global < 1.0);
        const TrackMargins kept = t.margins();
        t.reset();
        expect_equals("t.margins().ramp", kept.ramp, t.margins().ramp);
        expect_equals("t.margins().global", kept.global, t.margins().global);
        t.clear_margins();
        expect_equals("t.margins().ramp", NO_TRACK_MARGIN, t.margins().ramp);
        expect_equals("t.margins().global", NO_TRACK_MARGIN, t.margins().global);
    });
    it("a track before any pilot, or with wrong span sizes, aborts (a programming error)", [] {
        PilotTracker t = assert_ok("PilotTracker of 40 pilots", PilotTracker::create(40));
        Buffer<Cf> g = assert_ok("Buffer g of 40 gains", Buffer<Cf>::create(40));
        assert_aborts("track() with no pilots stored", "PilotTracker: no pilots stored (call advance() first)", [&] { (void)t.track(4, 40, g.span()).is_error(); });
        assert_aborts("track_at_pilots() with no pilots stored", "PilotTracker::track_at_pilots: no pilots stored (call advance() first)", [&] { (void)t.track_at_pilots(4, g.span()).is_error(); });
        const int32_t pos[3] = {0, 16, 32};
        const Cf z[3] = {Cf(1, 0), Cf(1, 0), Cf(1, 0)};
        assert_aborts("advance() with 3 positions and 2 values", "PilotTracker::advance: pos, z and ref sizes differ", [&] { (void)t.advance(Span<const int32_t>(pos, 3), Span<const Cf>(z, 2), Span<const Cf>(z, 3)).is_error(); });
        assert_aborts("advance() with 3 positions and 2 references", "PilotTracker::advance: pos, z and ref sizes differ", [&] { (void)t.advance(Span<const int32_t>(pos, 3), Span<const Cf>(z, 3), Span<const Cf>(z, 2)).is_error(); });
        const Burst b = make_burst(100, 0.0, 1.0, 0.0, 5, 0.3);
        feed(t, b);
        Buffer<Cf> wrong = assert_ok("Buffer of b.n + 1 gains", Buffer<Cf>::create(b.n + 1));
        assert_aborts("track() with b.n + 1 gains for b.n symbols", "PilotTracker: gain size differs from n_symbols", [&] { (void)t.track(4, b.n, wrong.span()).is_error(); });
        assert_aborts("track_at_pilots() with a gain span of the wrong size", "PilotTracker::track_at_pilots: gain size differs from the pilot count", [&] { (void)t.track_at_pilots(4, g.slice(0, t.count() + 1)).is_error(); });
    });
});
