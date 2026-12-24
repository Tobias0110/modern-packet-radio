// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "rx/idle_gate.h"

#include <cmath>

#include "base/buffer.h"
#include "modem_constants.h"
#include "rx/search.h"
#include "test_framework.h"
#include "tx/pulse.h"
#include "tx/sequences.h"

using namespace modem;
using namespace test_framework;

namespace {

typedef std::complex<float> Cf;

void fill_noise(Span<Cf> x, uint32_t seed, float amp) {
    uint32_t s = seed;
    for (ptrdiff_t i = 0; i < x.size(); i++) {
        s = s * 1664525u + 1013904223u;
        const float re = static_cast<float>(static_cast<int32_t>(s)) / 2147483648.0f;
        s = s * 1664525u + 1013904223u;
        x[i] = Cf(re * amp, amp * static_cast<float>(static_cast<int32_t>(s)) / 2147483648.0f);
    }
}

// the preamble at 8 samples per symbol (the base symbol rate at 56.6 kS/s), shaped by the plain RRC, symbol 0 peak at index `first`, rotated by cfo_hz
void add_preamble(Span<Cf> z, int32_t first, float amp, double cfo_hz) {
    Buffer<Cf> pre = assert_ok("Buffer of the preamble symbols", Buffer<Cf>::create(PREAMBLE_LEN));
    assert_true("frank(8, pre.span()).has_value()", frank(8, pre.span()).has_value());
    Buffer<float> h = assert_ok("Buffer of 129 RRC taps", Buffer<float>::create(129));
    assert_true("rrc_taps(RRC_ALPHA, 8, RRC_SPAN, 0.0, h.span()).has_value()", rrc_taps(RRC_ALPHA, 8, RRC_SPAN, 0.0, h.span()).has_value());
    const double pi = 3.14159265358979323846;
    for (int32_t k = 0; k < PREAMBLE_LEN; k++)
        for (int32_t u = 0; u < 129; u++) {
            const int32_t idx = first + 8 * k + u - 64;
            if (idx < 0 || idx >= z.size())
                continue;
            const double ang = 2.0 * pi * cfo_hz * static_cast<double>(idx) / 56600.0;
            const Cf rot(static_cast<float>(std::cos(ang)), static_cast<float>(std::sin(ang)));
            z[idx] += amp * h[u] * pre[k] * rot;
        }
}

}  // namespace

static TestSuite idle_gate_suite("IdleGate", [](Tester& it) {
    it("the gate thresholds of the kinds B, D and Off", [] {
        expect_near("idle_gate_threshold(IdleGateKind::B)", 0.20, idle_gate_threshold(IdleGateKind::B), 1e-15);
        expect_near("idle_gate_threshold(IdleGateKind::D)", 0.17, idle_gate_threshold(IdleGateKind::D), 1e-15);
        expect_near("idle_gate_threshold(IdleGateKind::Off)", 0.0, idle_gate_threshold(IdleGateKind::Off), 1e-15);
    });
    it("the statistic exists only where the whole window lies inside the stream, in absolute indices", [] {
        IdleGate gate = assert_ok("IdleGate", IdleGate::create());
        Buffer<Cf> z = assert_ok("Buffer of 3000 samples", Buffer<Cf>::create(3000));
        fill_noise(z.span(), 3, 1.0f);
        double rho = -1.0;
        expect_true("!gate.statistic(z.const_span(), 0, 543, 0, rho)", !gate.statistic(z.const_span(), 0, 543, 0, rho));    // lo = c - 544 = -1: outside
        expect_true("gate.statistic(z.const_span(), 0, 544, 0, rho)", gate.statistic(z.const_span(), 0, 544, 0, rho));
        expect_true("rho > 0.0 && rho < 1.0", rho > 0.0 && rho < 1.0);
        expect_true("gate.statistic(z.const_span(), 0, 3000 - 1049, 0, rho)", gate.statistic(z.const_span(), 0, 3000 - 1049, 0, rho));
        expect_true("!gate.statistic(z.const_span(), 0, 3000 - 1048, 0, rho)", !gate.statistic(z.const_span(), 0, 3000 - 1048, 0, rho));   // hi = c + 1049 > 3000
        // absolute indices: the same stream seen from z0 = 1000
        double a, b;
        expect_true("gate.statistic(z.const_span(), 0, 1200, 3000, a)", gate.statistic(z.const_span(), 0, 1200, 3000, a));
        expect_true("gate.statistic(z.const_span(), 1000, 2200, 3000, b)", gate.statistic(z.const_span(), 1000, 2200, 3000, b));
        expect_true("!gate.statistic(z.const_span(), 1000, 1500, 3000, b)", !gate.statistic(z.const_span(), 1000, 1500, 3000, b));   // lo = 1500 - 544 < 1000
    });
    it("noise gives a low statistic, a clean preamble a high one, and a CFO is found at its own hypothesis", [] {
        IdleGate gate = assert_ok("IdleGate", IdleGate::create());
        Buffer<Cf> z = assert_ok("Buffer of 4000 samples", Buffer<Cf>::create(4000));
        fill_noise(z.span(), 7, 0.3f);
        double noise_rho = 0.0, again = 0.0;
        expect_true("gate.statistic(z.const_span(), 0, 2000, 0, noise_rho)", gate.statistic(z.const_span(), 0, 2000, 0, noise_rho));
        expect_true("gate.statistic(z.const_span(), 0, 2000, 0, again)", gate.statistic(z.const_span(), 0, 2000, 0, again));
        expect_true("noise_rho == again", noise_rho == again);           // no state between calls
        expect_true("noise_rho < 0.4", noise_rho < 0.4);              // noise: median 0.14, 99.9 % 0.24
        // a clean preamble: symbol 0 at index 2000 + 8, the search centre c is within +-60 symbols
        add_preamble(z.span(), 2008, 3.0f, 0.0);
        double rho0 = 0.0, rho_wrong = 0.0;
        expect_true("gate.statistic(z.const_span(), 0, 2000, 0, rho0)", gate.statistic(z.const_span(), 0, 2000, 0, rho0));
        expect_true("rho0 > 0.8", rho0 > 0.8);
        expect_true("gate.statistic(z.const_span(), 0, 2000, 6000, rho_wrong)", gate.statistic(z.const_span(), 0, 2000, 6000, rho_wrong));
        expect_true("rho_wrong < rho0", rho_wrong < rho0);
        // the same burst rotated by +3000 Hz: found at the +3000 Hz hypothesis (sign of the derotation), not at 0
        fill_noise(z.span(), 7, 0.3f);
        add_preamble(z.span(), 2008, 3.0f, 3000.0);
        double r3 = 0.0, r0 = 0.0, rm3 = 0.0;
        expect_true("gate.statistic(z.const_span(), 0, 2000, 3000, r3)", gate.statistic(z.const_span(), 0, 2000, 3000, r3));
        expect_true("gate.statistic(z.const_span(), 0, 2000, 0, r0)", gate.statistic(z.const_span(), 0, 2000, 0, r0));
        expect_true("gate.statistic(z.const_span(), 0, 2000, -3000, rm3)", gate.statistic(z.const_span(), 0, 2000, -3000, rm3));
        expect_true("r3 > 0.8", r3 > 0.8);
        expect_true("r3 > r0 && r3 > rm3", r3 > r0 && r3 > rm3);   // the correlation bins absorb part of a CFO, so the wrong hypotheses are only lower
    });
});
