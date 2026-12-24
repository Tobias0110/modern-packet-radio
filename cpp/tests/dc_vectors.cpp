// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// kind "dc_removal" of cpp/tests/vectors/dc_removal.json (tools/gen_cpp_dc_vectors.py, task 0092 A). Test code only.
#include "dc_vectors.h"

#include <cmath>
#include <complex>
#include <cstdio>
#include <cstring>

#include "base/buffer.h"
#include "rx/dc_remover.h"
#include "rx/equalizer.h"
#include "test_framework.h"

using namespace test_framework;

namespace modem_test {

using modem::Buffer;
using modem::DcRemover;
using modem::Span;
typedef std::complex<float> Cf;
typedef std::complex<double> Cd;

namespace {

struct Worst {
    double est = 0.0, sample = 0.0, sum = 0.0, nv = 0.0, weight = 0.0;
    long commits = 0, samples = 0, cases = 0;
};

// sample n of the generator's stream (tools/gen_cpp_dc_vectors.py stream(): the same float32 operations in the same order)
Cf stream_sample(int64_t n, const JsonValue& pieces, const JsonValue& bursts, float amp, float gain) {
    const uint32_t g = static_cast<uint32_t>(static_cast<uint64_t>(n) * 2654435761ull);   // mod 2^32
    float re = static_cast<float>(static_cast<int32_t>(g >> 16) - 32768) / 32768.0f;
    float im = static_cast<float>(static_cast<int32_t>(g & 0xFFFFu) - 32768) / 32768.0f;
    float a = amp;
    for (int32_t i = 0; i < bursts.count(); i++) {
        if (n >= bursts.at(i).at(0).as_int() && n < bursts.at(i).at(1).as_int())
            a = amp * gain;
    }
    re = re * a;
    im = im * a;
    float lr = 0.0f, li = 0.0f;
    for (int32_t i = 0; i < pieces.count(); i++) {
        if (n >= pieces.at(i).at(0).as_int()) {
            lr = static_cast<float>(pieces.at(i).at(1).as_number());
            li = static_cast<float>(pieces.at(i).at(2).as_number());
        }
    }
    return Cf(re + lr, im + li);
}

bool in_ranges(int64_t n, const JsonValue& ranges) {
    for (int32_t i = 0; i < ranges.count(); i++) {
        if (n >= ranges.at(i).at(0).as_int() && n < ranges.at(i).at(1).as_int())
            return true;
    }
    return false;
}

void check_stage(const JsonValue& c, Worst& worst) {
    const int64_t total = c.get("total").as_int();
    const JsonValue pieces = c.get("pieces"), bursts = c.get("bursts"), blanks = c.get("blanks"), ops = c.get("ops"), estimates = c.get("estimates");
    const float amp = static_cast<float>(c.get("amp").as_number()), gain = static_cast<float>(c.get("burst_gain").as_number());
    double line = 0.0;
    for (int32_t i = 0; i < pieces.count(); i++)
        line = std::fmax(line, std::abs(Cd(pieces.at(i).at(1).as_number(), pieces.at(i).at(2).as_number())));
    Buffer<Cf> out = assert_ok("Buffer for the subtracted stream", Buffer<Cf>::create(total));
    DcRemover dc = assert_ok("DcRemover::create()", DcRemover::create());
    int32_t next_est = 0;
    for (int32_t k = 0; k < ops.count(); k++) {
        const JsonValue op = ops.at(k);
        const String kind = op.at(0).as_string();
        if (kind.equals(String::from_literal("sub"))) {
            const int64_t first = op.at(1).as_int(), n = op.at(2).as_int();
            for (int64_t i = 0; i < n; i++)
                out[first + i] = stream_sample(first + i, pieces, bursts, amp, gain);
            dc.subtract(out.span().slice(first, n), first);
        } else if (kind.equals(String::from_literal("acc"))) {
            const int64_t first = op.at(1).as_int(), n = op.at(2).as_int();
            Buffer<Cf> blk = assert_ok("Buffer for the blanker output", Buffer<Cf>::create(n));
            for (int64_t i = 0; i < n; i++)
                blk[i] = in_ranges(first + i, blanks) ? Cf(0.0f, 0.0f) : out[first + i];
            dc.accumulate(blk.const_span(), first);
        } else if (kind.equals(String::from_literal("exc"))) {
            dc.exclude(op.at(1).as_int(), op.at(2).as_int());
        } else {
            dc.commit(op.at(1).as_int());
            if (next_est < estimates.count() && estimates.at(next_est).at(0).as_int() == k) {
                const Cd want(estimates.at(next_est).at(1).as_number(), estimates.at(next_est).at(2).as_number());
                worst.est = std::fmax(worst.est, std::abs(dc.estimate() - want) / line);
                worst.commits++;
                next_est++;
            }
        }
    }
    expect_equals("every recorded estimate was compared", estimates.count(), next_est);
    const modem::DcStats st = dc.stats();
    const JsonValue s = c.get("stats");
    expect_equals("stats: folded", s.get("folded").as_int(), st.folded);
    expect_equals("stats: skipped", s.get("skipped").as_int(), st.skipped);
    expect_equals("stats: dropped", s.get("dropped").as_int(), st.dropped);
    expect_equals("stats: late", s.get("late").as_int(), st.late);
    const JsonValue samples = c.get("samples");
    for (int32_t i = 0; i < samples.count(); i++) {
        const int64_t n = samples.at(i).at(0).as_int();
        const Cd want(samples.at(i).at(1).as_number(), samples.at(i).at(2).as_number());
        worst.sample = std::fmax(worst.sample, std::abs(Cd(out[n]) - want) / line);
        worst.samples++;
    }
    Cd sum(0.0, 0.0);
    double mag = 0.0;
    for (int64_t i = 0; i < total; i++) {
        sum += Cd(out[i]);
        mag += std::abs(Cd(out[i]));
    }
    const Cd want_sum(c.get("out_sum").at(0).as_number(), c.get("out_sum").at(1).as_number());
    worst.sum = std::fmax(worst.sum, std::abs(sum - want_sum) / mag);
    worst.cases++;
}

Buffer<Cf> hex_cf(const JsonValue& v, ptrdiff_t count) {
    Buffer<Cf> out = assert_ok("Buffer for the complex values", Buffer<Cf>::create(count));
    const Buffer<uint8_t> bytes = assert_ok("hex string", hex_to_bytes(v.as_string()));
    assert_equals("8 bytes per complex64 value", count * 8, bytes.size());
    std::memcpy(out.data(), bytes.data(), static_cast<size_t>(count) * 8);
    return out;
}

Buffer<Cd> hex_cd(const JsonValue& v, ptrdiff_t count) {
    Buffer<Cd> out = assert_ok("Buffer for the complex values", Buffer<Cd>::create(count));
    const Buffer<uint8_t> bytes = assert_ok("hex string", hex_to_bytes(v.as_string()));
    assert_equals("16 bytes per complex128 value", count * 16, bytes.size());
    std::memcpy(out.data(), bytes.data(), static_cast<size_t>(count) * 16);
    return out;
}

void check_column(const JsonValue& c, Worst& worst) {
    const int32_t rows = static_cast<int32_t>(c.get("rows").as_int()), stride = static_cast<int32_t>(c.get("stride").as_int());
    const Buffer<Cf> R = hex_cf(c.get("R_hex"), static_cast<ptrdiff_t>(rows) * stride), b = hex_cf(c.get("b_hex"), rows);
    const Buffer<Cd> column = hex_cd(c.get("column_hex"), rows);
    Buffer<Cd> w = assert_ok("Buffer for the weights", Buffer<Cd>::create(stride + 1));
    const modem::EqSelection sel = assert_ok("eq_train_select_column", modem::eq_train_select_column(R.const_span(), rows, stride, b.const_span(),
                                                                                                        Span<const int32_t>(), column.const_span(), c.get("const_tol").as_number(), w.span()));
    expect_true("trained", sel.succeeded());
    expect_equals("taps", c.get("taps").as_int(), static_cast<int64_t>(sel.taps));
    expect_equals("constant chosen", c.get("constant").as_bool(), sel.constant);
    worst.nv = std::fmax(worst.nv, std::fabs(sel.nv - c.get("nv").as_number()) / c.get("nv").as_number());
    const JsonValue want = c.get("weights");
    double big = 0.0;
    for (int32_t j = 0; j <= stride; j++)
        big = std::fmax(big, std::abs(Cd(want.at(j).at(0).as_number(), want.at(j).at(1).as_number())));
    for (int32_t j = 0; j <= stride; j++)
        worst.weight = std::fmax(worst.weight, std::abs(w[j] - Cd(want.at(j).at(0).as_number(), want.at(j).at(1).as_number())) / big);
}

}  // namespace

void check_dc_removal(const JsonValue& root, const char* path) {
    const JsonValue k = root.get("constants");
    expect_equals("DC_CHUNK of the file", k.get("chunk").as_int(), static_cast<int64_t>(modem::DC_CHUNK));
    expect_equals("DC_RING of the file", k.get("ring").as_int(), static_cast<int64_t>(modem::DC_RING));
    expect_equals("DC_TAU_CHUNKS of the file", k.get("tau_chunks").as_int(), static_cast<int64_t>(modem::DC_TAU_CHUNKS));
    expect_equals("DC_GUARD of the file", k.get("guard").as_int(), static_cast<int64_t>(modem::DC_GUARD));
    expect_equals("DC_EDGE_HOLD of the file", k.get("edge_hold").as_int(), static_cast<int64_t>(modem::DC_EDGE_HOLD));
    Worst worst;
    const JsonValue stage = root.get("stage");
    for (int32_t i = 0; i < stage.count(); i++)
        check_stage(stage.at(i), worst);
    const JsonValue column = root.get("column");
    for (int32_t i = 0; i < column.count(); i++)
        check_column(column.at(i), worst);
    expect_true("estimates within 1e-9 of the line", worst.est <= 1e-9);
    expect_true("output samples within 1e-6 of the line", worst.sample <= 1e-6);
    expect_true("output sums within 1e-9 relative", worst.sum <= 1e-9);
    expect_true("column fit nv within 1e-6 relative", worst.nv <= 1e-6);
    expect_true("column fit weights within 1e-5 of the largest", worst.weight <= 1e-5);
    printf("    %s: %ld stage cases, %ld commits (worst %.2g of the line), %ld samples (worst %.2g), sum %.2g; %d column fits (nv %.2g, weights %.2g)\n", path,
           worst.cases, worst.commits, worst.est, worst.samples, worst.sample, worst.sum, column.count(), worst.nv, worst.weight);
}

}  // namespace modem_test
