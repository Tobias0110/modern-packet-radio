// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Task 0075 item 3b (last part): the C++ demodulator core (src/rx/demodulator.h) against the Python receiver on recordings written by
// analysis/demod_port_0075.py (differential run, one case file per chunk). Standalone program; also built with ASan + UBSan.
//   demod_port_check CASEFILE [--max-listed N] [--max-samples N] [--verbose]
// Case file (little endian), repeated until the end: int64 id, int32 n_samples, n_groups, python_error, pad; n_samples x (float32 re, im); n_groups x group:
//   int64 edge, int32 n_cells, pad, 3 x (int64 n0, float64 cfo, float64 rho)                         the candidate (search v2) of the Python run
//   int32 stage_ran (a Python header stage ran), int32 found (a burst of receive() belongs to the group)
//   found: int64 start, float64 start_f, cfo; int32 hdr_ok, header_taps, status (0 ok, 1 header, 2 truncated), has_pay; int32[10] type, version, dest, seq, mode,
//          rate, length, ack, sinr, src_ssid; char[8] source; float64 sinr_hdr_train_db, sinr_hdr_db; 196 x complex64 (equalised header symbols);
//          has_pay: int32 n_cw, pay_ok, taps, half, user_len, nz; float64 sfo_ppm, nv0, sinr_train_db, sinr_pilot_db, sinr_pay_db, n_block; uint8[16] cw_ok;
//          float64[13] clock costs; user bytes; nz x complex64 (equalised payload block, when it is short enough)
// Per group: Demodulator::demodulate on the Python candidate cells (the C++ run does its own refine, rounds, header, payload). Comparison: found / stage,
// refine start (integer: any difference is a FAIL, ties excepted), start_f, CFO, header decision and fields, tap counts, SINR figures, equalised symbols, clock
// grid argmin, sample-clock estimate, half window, noise, payload status, cw_ok, user bytes of the codewords that pass. A difference is a float tie only when
// the C++ run (or the Python costs) show a decision variable within the rule of tie_rule.h of its alternative; the rest of that stage chain is then reported,
// not compared. Tie kinds (task 0075 item 3d): refine_start (start_f at the rounding edge, relative 1e-6 of start_f), tap_select (PRESS gap below PRESS_TIE_REL of
// tie_rule.h, also for a hidden first selection whose effect shows only in nv / z / SINR), static_local, global_argmax (static header gain grid), ramp_argmax (float32
// ramp spectrum), half_window, clock_cost_decision (a tap-count or ramp decision inside the 13 clock cost evaluations flipped), clock_parabola (parabola vertex of flat
// costs, bound from the measured cost differences), clock_grid_argmin, decode_quant_edge. RESULT line: counts, failures per kind, ties per kind with the largest relative difference, largest errors.
// Exit code 0 when no failure, 1 otherwise, 2 on a file error.
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include "file_read.h"
#include "base/buffer.h"
#include "fec/quantise.h"
#include "frame/payload.h"
#include "rx/demap.h"
#include "rx/demodulator.h"
#include "rx/payload_decode.h"
#include "tie_rule.h"
#include "tx/mapper.h"
#include "must.h"

using namespace modem;
using namespace port_check;
using namespace modem_tool;

namespace {

typedef std::complex<float> Cf;

const double BOUND_START_F = 0.01;
const double BOUND_CFO_HZ = 0.5;
const double BOUND_SINR_DB = 0.01;
const double BOUND_SFO_PPM = 0.05;
const double BOUND_NV_REL = 1e-3;
const double BOUND_Z_REL = 1e-3;
const int32_t PY_HDR_Z = 196;
const int32_t PY_Z_STORE_MAX = 6000;

enum FailKind {
    F_STAGE_RAN, F_FOUND, F_REFINE_START, F_REFINE_START_F, F_REFINE_CFO, F_HDR_OK, F_HDR_FIELDS, F_HDR_TAPS, F_HDR_SINR, F_HDR_Z, F_PAY_STATUS, F_PAY_NCW, F_CLOCK_ARGMIN,
    F_SFO, F_PAY_TAPS, F_PAY_HALF, F_PAY_SINR, F_PAY_NV, F_PAY_Z, F_CW_OK, F_USER_BYTES, F_PAYLOAD_OK, F_SINR_PAY, F_CPP_ERROR, F_COUNT
};
const char* const FAIL_NAMES[F_COUNT] = {"stage_ran", "found", "refine_start", "refine_start_f", "refine_cfo", "hdr_ok", "hdr_fields", "hdr_taps", "hdr_sinr", "hdr_z", "pay_status",
                                         "pay_ncw", "clock_argmin", "sfo", "pay_taps", "pay_half", "pay_sinr", "pay_nv", "pay_z", "cw_ok", "user_bytes", "payload_ok",
                                         "sinr_pay", "cpp_error"};

enum TieKind { T_REFINE_START, T_TAP_SELECT, T_STATIC_LOCAL, T_CLOCK_ARGMIN, T_HALF_WINDOW, T_DECODE_QUANT_EDGE, T_GLOBAL_ARGMAX, T_RAMP_ARGMAX, T_CLOCK_COST, T_CLOCK_PARABOLA, T_COUNT };
const char* const TIE_NAMES[T_COUNT] = {"refine_start", "tap_select", "static_local", "clock_grid_argmin", "half_window", "decode_quant_edge", "global_argmax", "ramp_argmax", "clock_cost_decision", "clock_parabola"};

enum ErrKind { E_START_F, E_CFO, E_HDR_SINR_TRAIN, E_HDR_SINR, E_HDR_Z, E_SFO, E_PAY_SINR_TRAIN, E_PAY_SINR_PILOT, E_PAY_SINR, E_PAY_NV, E_PAY_Z, E_COST, E_COUNT };
const char* const ERR_NAMES[E_COUNT] = {"start_f", "cfo_hz", "hdr_sinr_train_db", "hdr_sinr_db", "hdr_z_rel_rms", "sfo_ppm", "pay_sinr_train_db", "pay_sinr_pilot_db", "pay_sinr_db",
                                        "pay_nv_rel", "pay_z_rel_rms", "clock_cost_rel"};

// Task 0089 A.3: the C++ statuses that stand for "the Python reference raised". Python's receive() reports ok / header / truncated (PY_STATUS of
// analysis/demod_port_0075.py) and raises where the C++ demodulator reports one of the five causes below (its equaliser fit, clock search or regressor
// positions fail); a case whose Python run raised is not compared, and a C++ result with one of these causes (or an erased codeword) counts as the same
// outcome. The other values compare one to one (NO_HEADER: no Python burst; HEADER_FAILED: "header"; HEADER_ONLY: "ok" without payload;
// PAYLOAD_TRUNCATED: "truncated"; PAYLOAD_DECODED: "ok" with payload) or have no Python counterpart (PAYLOAD_TOO_LONG, PAYLOAD_BAD_FIELDS: listed).
// Every value is listed (no default), so a new value does not compile until it is placed here.
static bool python_raises_for(DemodStatus s) {
    switch (s) {
        case DemodStatus::HEADER_EQ_NOT_TRAINABLE:
        case DemodStatus::HEADER_POSITIONS_OUTSIDE:
        case DemodStatus::PAYLOAD_EQ_NOT_TRAINABLE:
        case DemodStatus::PAYLOAD_CLOCK_NOT_ESTIMABLE:
        case DemodStatus::PAYLOAD_POSITIONS_OUTSIDE:
            return true;
        case DemodStatus::NO_HEADER:
        case DemodStatus::HEADER_FAILED:
        case DemodStatus::HEADER_ONLY:
        case DemodStatus::PAYLOAD_TRUNCATED:
        case DemodStatus::PAYLOAD_TOO_LONG:
        case DemodStatus::PAYLOAD_BAD_FIELDS:
        case DemodStatus::PAYLOAD_DECODED:
            return false;
    }
    return false;
}
constexpr int N_STATUS = static_cast<int>(DemodStatus::PAYLOAD_POSITIONS_OUTSIDE) + 1;

struct Stats {
    long cases = 0, bad_cases = 0, errors = 0, groups = 0, skipped_python_error = 0, python_error_cpp_status = 0, python_error_cpp_other = 0, busy_groups = 0;
    long python_error_by_status[N_STATUS] = {0};   // the C++ status of every group of a Python-error case (task 0089 A.3: per cause)
    long fails[F_COUNT] = {0};
    TieCounter ties[T_COUNT];
    double max_err[E_COUNT] = {0.0};
    // counts compared
    long found = 0, header_ok = 0, header_failed = 0, header_only = 0, payload_decoded = 0, truncated = 0, codewords = 0, codewords_ok = 0, user_bytes_compared = 0, clock_searched = 0,
         no_python_burst = 0, too_long = 0, bad_fields = 0, cw_mismatch_both_fail = 0, tie_skipped_groups = 0, rounds_gt1 = 0;
    long taps_hdr[10] = {0}, taps_pay[10] = {0};
};

struct Expected {
    int32_t stage_ran = 0, found = 0;
    int64_t start = 0;
    double start_f = 0.0, cfo = 0.0;
    int32_t hdr_ok = 0, header_taps = 0, status = 0, has_pay = 0;
    int32_t hdr[10] = {0};
    char source[9] = {0};
    double sinr_hdr_train = 0.0, sinr_hdr = 0.0;
    int32_t n_cw = 0, pay_ok = 0, taps = 0, half = 0, user_len = 0, nz = 0;
    double sfo = 0.0, nv0 = 0.0, sinr_train = 0.0, sinr_pilot = 0.0, sinr_pay = 0.0, n_block = 0.0;
    uint8_t cw_ok[16] = {0};
    double costs[13] = {0.0};
};


void note_err(Stats& st, ErrKind k, double v) {
    if (std::isfinite(v) && v > st.max_err[k])
        st.max_err[k] = v;
}

// NaN-safe comparison of two SINR-like values: both NaN is equal; returns the absolute difference (infinity when only one is NaN)
double diff_nan(double a, double b) {
    if (std::isnan(a) && std::isnan(b))
        return 0.0;
    if (std::isnan(a) || std::isnan(b))
        return HUGE_VAL;
    return std::fabs(a - b);
}

// Decision margins of the header stage (kept round) that excuse a difference of the header z or SINR figures downstream of the decision: returns the tie kind
// (or -1) and the margin. The tap-count PRESS decisions use PRESS_TIE_REL, the others FLOAT_TIE_REL (tie_rule.h); the local ramp only counts when the local gain
// was used.
int32_t header_decision_tie(const DemodDiagnostics& dg, bool local, double& margin) {
    if (dg.header_global_margin < FLOAT_TIE_REL) {
        margin = dg.header_global_margin;
        return T_GLOBAL_ARGMAX;
    }
    if (local && dg.header_ramp_margin < FLOAT_TIE_REL) {
        margin = dg.header_ramp_margin;
        return T_RAMP_ARGMAX;
    }
    if (dg.header_tap_margin < PRESS_TIE_REL) {
        margin = dg.header_tap_margin;
        return T_TAP_SELECT;
    }
    if (dg.static_local_margin < FLOAT_TIE_REL) {
        margin = dg.static_local_margin;
        return T_STATIC_LOCAL;
    }
    return -1;
}

// The same for the payload stage: a decision of the payload chain (tap counts of the training and the retraining, half window, ramp argmax of the gain tracking)
// within its tie rule makes the equaliser output, noise and SINR downstream of it legitimately different.
int32_t payload_decision_tie(const DemodDiagnostics& dg, double& margin) {
    if (dg.tap_margin < PRESS_TIE_REL) {
        margin = dg.tap_margin;
        return T_TAP_SELECT;
    }
    if (dg.half_margin < FLOAT_TIE_REL) {
        margin = dg.half_margin;
        return T_HALF_WINDOW;
    }
    if (dg.pay_ramp_margin < FLOAT_TIE_REL) {
        margin = dg.pay_ramp_margin;
        return T_RAMP_ARGMAX;
    }
    return -1;
}

// Decision inside the 13 clock cost evaluations that changes a cost beyond the float32 error: the tap selection of the 36-symbol training or the ramp argmax.
int32_t clock_cost_tie(const DemodDiagnostics& dg, double& margin) {
    if (dg.clock_tap_margin < PRESS_TIE_REL) {
        margin = dg.clock_tap_margin;
        return T_CLOCK_COST;
    }
    if (dg.clock_ramp_margin < FLOAT_TIE_REL) {
        margin = dg.clock_ramp_margin;
        return T_CLOCK_COST;
    }
    return -1;
}

// First-order propagation of the cost differences into the parabola vertex of clock_grid_pick (ppm = centre + 0.5 step (a - d) / (a - 2 b + d)): a bound of the
// ppm difference, in ppm, that two cost vectors within BOUND_COST_REL of each other can produce at the argmin `best` (0 when no vertex is used). Costs are those of Python.
double parabola_sensitivity(Span<const double> costs, Span<const double> cpp_costs, int32_t best) {
    if (best <= 0 || best >= CLOCK_GRID_POINTS - 1)
        return 0.0;
    const double a = costs[best - 1], b = costs[best], d = costs[best + 1];
    const double da = std::fabs(cpp_costs[best - 1] - a), db = std::fabs(cpp_costs[best] - b), dd = std::fabs(cpp_costs[best + 1] - d);
    const double den = a - 2.0 * b + d;
    if (!(den > 0.0))
        return 0.0;
    return 0.5 * RX_SFO_STEP_PPM * ((da + dd) / den + std::fabs(a - d) * (da + 2.0 * db + dd) / (den * den));
}

double relative_rms(Span<const Cf> a, Span<const Cf> b) {
    const ptrdiff_t n = b.size();
    double num = 0.0, den = 0.0;
    for (ptrdiff_t i = 0; i < n; i++) {
        num += std::norm(a[i] - b[i]);
        den += std::norm(b[i]);
    }
    return den > 0.0 ? std::sqrt(num / den) : 0.0;
}

// Decode tie: does a quantiser value of this codeword lie within the float rule of an x.5 boundary (or its demapper resolution)? Run on the C++ symbols.
// symbols / nv: the data symbols of the codeword (pilots removed), bps bits per symbol, n_llr the coded bits kept. True when at least one |llr x scale| is within
// FLOAT_TIE_REL x max(|v|, 1) + scale x 8e-7 (|y| + 2) / nv of a boundary x.5.
bool quantiser_edge_near(Span<const Cf> symbols, Span<const float> nv, int32_t bps, int32_t n_llr, Buffer<float>& llr, double& rel_out) {
    const int32_t n = static_cast<int32_t>(symbols.size());
    auto demapped = soft_demap(symbols, nv, bps, llr.slice(0, static_cast<ptrdiff_t>(n) * bps));
    if (!demapped.has_value() || !status_succeeded(demapped.value()))
        return false;
    auto scale = adaptive_scale(llr.slice(0, n_llr));
    if (!scale.succeeded())
        return false;
    const double sc = scale.scale;
    for (int32_t k = 0; k < n_llr; k++) {
        const double v = std::fabs(static_cast<double>(llr[k]) * sc);
        const double edge = std::floor(v) + 0.5;
        const int32_t sym = k / bps;
        const double extra = sc * 8e-7 * (std::abs(symbols[sym]) + 2.0) / nv[sym];
        const double tol = FLOAT_TIE_REL * std::fmax(v, 1.0) + extra;
        if (std::fabs(v - edge) <= tol) {
            rel_out = std::fabs(v - edge) / std::fmax(v, 1.0);
            return true;
        }
    }
    return false;
}

}  // namespace

int main(int argc, char** argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: demod_port_check CASEFILE [--max-listed N] [--max-samples N] [--verbose]\n");
        return 2;
    }
    int max_listed = 20;
    int32_t max_samples = DEMOD_DEFAULT_PAYLOAD_SAMPLES;
    bool verbose = false;
    for (int i = 2; i < argc; i++) {
        if (strcmp(argv[i], "--max-listed") == 0 && i + 1 < argc)
            max_listed = atoi(argv[++i]);
        else if (strcmp(argv[i], "--max-samples") == 0 && i + 1 < argc)
            max_samples = atoi(argv[++i]);
        else if (strcmp(argv[i], "--verbose") == 0)
            verbose = true;
    }
    FILE* f = fopen(argv[1], "rb");
    if (f == nullptr) {
        fprintf(stderr, "demod_port_check: cannot open %s\n", argv[1]);
        return 2;
    }
    auto demod_or = Demodulator::create(max_samples);
    if (demod_or.is_error()) {
        fprintf(stderr, "demod_port_check: %s\n", demod_or.error().message().chars());
        return 2;
    }
    Demodulator demod = demod_or.release_value();
    // The Python reference (analysis/rx_v1.py) runs with EQ_V3B = False unless the case generator turns it on: this checker compares with the Python default, so V3b is
    // off here (RX_EQ_V3B_DEFAULT is the product default); DEMOD_PORT_V3B=1 switches it on for a comparison with a Python run with rx_v1.EQ_V3B = True (task 0091 V.3).
    const char* v3b_env = getenv("DEMOD_PORT_V3B");
    demod.set_v3b(v3b_env != nullptr && strcmp(v3b_env, "1") == 0);
    // Task 0092 A (b): the DC regressor as the Python side runs it (analysis/demod_port_0075.py sets DEMOD_PORT_DC_FIT = 0 | 1 from rx_v1.DC_FIT); unset = off
    const char* dc_env = getenv("DEMOD_PORT_DC_FIT");
    demod.set_dc_fit(dc_env != nullptr && strcmp(dc_env, "1") == 0);
    demod.set_diagnostics(true);
    const int32_t max_file_samples = 1 << 20;
    Buffer<Cf> y = must(Buffer<Cf>::create(max_file_samples));
    Buffer<uint8_t> py_user = must(Buffer<uint8_t>::create(MAX_USER_BYTES + 16));
    Buffer<Cf> py_hdr_z = must(Buffer<Cf>::create(PY_HDR_Z));
    Buffer<Cf> py_pay_z = must(Buffer<Cf>::create(PY_Z_STORE_MAX));
    Buffer<float> llr_scratch = must(Buffer<float>::create(8 * MAX_CW_BYTES * 6 / 2 + 64));
    Buffer<Cf> cw_symbols = must(Buffer<Cf>::create(8 * MAX_CW_BYTES + 64));
    Buffer<float> cw_nv = must(Buffer<float>::create(8 * MAX_CW_BYTES + 64));
    Stats st;
    int listed = 0, notes_listed = 0;
    for (;;) {
        int64_t id;
        int32_t head[4];
        if (!read_bytes<8>(f, id))
            break;
        if (!read_bytes<16>(f, head)) {
            fprintf(stderr, "demod_port_check: truncated case header\n");
            return 2;
        }
        const int32_t n = head[0], n_groups = head[1], python_error = head[2];
        if (n < 0 || n > max_file_samples || n_groups < 0 || n_groups > 256) {
            fprintf(stderr, "demod_port_check: bad case sizes\n");
            return 2;
        }
        if (!read_span<sizeof(Cf)>(f, y.slice(0, n))) {
            fprintf(stderr, "demod_port_check: truncated samples\n");
            return 2;
        }
        st.cases++;
        bool bad = false;
        for (int g = 0; g < n_groups; g++) {
            SearchCandidate cand;
            memset(static_cast<void*>(&cand), 0, sizeof(cand));
            int32_t h2[2], flags[2];
            bool ok = read_bytes<8>(f, cand.edge) && read_bytes<8>(f, h2);
            cand.n_cells = h2[0];
            for (int c = 0; c < 3; c++)
                ok = ok && read_bytes<8>(f, cand.cells[c].n0) && read_bytes<8>(f, cand.cells[c].cfo_hz) && read_bytes<8>(f, cand.cells[c].rho);
            ok = ok && read_bytes<8>(f, flags);
            Expected ex;
            ex.stage_ran = flags[0];
            ex.found = flags[1];
            if (ok && ex.found) {
                int32_t hd[4];
                ok = read_bytes<8>(f, ex.start) && read_bytes<8>(f, ex.start_f) && read_bytes<8>(f, ex.cfo) && read_bytes<16>(f, hd) && read_bytes<40>(f, ex.hdr) &&
                     read_span<1>(f, Span<char>(ex.source, 8))   /* 8 bytes into char[9]: the last byte stays the NUL */ && read_bytes<8>(f, ex.sinr_hdr_train) && read_bytes<8>(f, ex.sinr_hdr) &&
                     read_span<sizeof(Cf)>(f, py_hdr_z.slice(0, PY_HDR_Z));
                ex.hdr_ok = hd[0];
                ex.header_taps = hd[1];
                ex.status = hd[2];
                ex.has_pay = hd[3];
                if (ok && ex.has_pay) {
                    int32_t pd[6];
                    double pv[6];
                    ok = read_bytes<24>(f, pd) && read_bytes<48>(f, pv) && read_bytes<16>(f, ex.cw_ok) && read_bytes<104>(f, ex.costs);
                    ex.n_cw = pd[0];
                    ex.pay_ok = pd[1];
                    ex.taps = pd[2];
                    ex.half = pd[3];
                    ex.user_len = pd[4];
                    ex.nz = pd[5];
                    ex.sfo = pv[0];
                    ex.nv0 = pv[1];
                    ex.sinr_train = pv[2];
                    ex.sinr_pilot = pv[3];
                    ex.sinr_pay = pv[4];
                    ex.n_block = pv[5];
                    if (ok && (ex.user_len < 0 || ex.user_len > MAX_USER_BYTES || ex.nz < 0 || ex.nz > PY_Z_STORE_MAX))
                        ok = false;
                    ok = ok && read_span<1>(f, py_user.slice(0, ex.user_len)) && read_span<sizeof(Cf)>(f, py_pay_z.slice(0, ex.nz));
                }
            }
            if (!ok) {
                fprintf(stderr, "demod_port_check: truncated group\n");
                return 2;
            }
            st.groups++;
            // the C++ run
            auto r_or = demod.demodulate(y.const_span().slice(0, n), 0, cand);
            if (python_error) {
                // the Python reference raised, so there is nothing to compare: C++ runs anyway. A status of "not decodable" (or an erased codeword) counts as
                // the same outcome, recorded as a deviation (task 0085 A); any other result is listed, not a failure; a C++ error stays a failure
                st.skipped_python_error++;
                if (r_or.is_error()) {
                    st.errors++;
                    st.fails[F_CPP_ERROR]++;
                    bad = true;
                    if (listed < max_listed) {
                        printf("MISMATCH case=%lld what=cpp_error group=%d (python error case) %s\n", static_cast<long long>(id), g, r_or.error().message().chars());
                        listed++;
                    }
                } else if (python_raises_for(r_or.value().status) || r_or.value().n_erased > 0) {
                    st.python_error_by_status[static_cast<int>(r_or.value().status)]++;
                    st.python_error_cpp_status++;
                } else {
                    st.python_error_by_status[static_cast<int>(r_or.value().status)]++;
                    st.python_error_cpp_other++;
                    if (notes_listed < max_listed) {   // own counter: the notes never crowd out a MISMATCH line
                        printf("NOTE case=%lld what=python_error_cpp_other group=%d status=%s\n", static_cast<long long>(id), g, status_name(r_or.value().status));
                        notes_listed++;
                    }
                }
                continue;
            }
            if (r_or.is_error()) {
                st.errors++;
                st.fails[F_CPP_ERROR]++;
                bad = true;
                if (listed < max_listed) {
                    printf("MISMATCH case=%lld what=cpp_error group=%d %s\n", static_cast<long long>(id), g, r_or.error().message().chars());
                    listed++;
                }
                continue;
            }
            const BurstResult r = r_or.release_value();
            bool group_bad = false;
            // failure: counted, listed
            struct Fail {
                NonNull<Stats> st;
                NonNull<bool> bad;
                NonNull<bool> group_bad;
                NonNull<int> listed;
                int max_listed;
                long long id;
                int g;
                void operator()(FailKind k, const char* detail) {
                    st->fails[k]++;
                    bad.ref() = true;
                    group_bad.ref() = true;
                    if (listed.ref() < max_listed) {
                        printf("MISMATCH case=%lld what=%s group=%d %s\n", id, FAIL_NAMES[k], g, detail);
                        listed.ref()++;
                    }
                }
            } fail{st, bad, group_bad, listed, max_listed, static_cast<long long>(id), g};
            char detail[256];
            const bool cpp_found = r.status != DemodStatus::NO_HEADER;
            if (!ex.found) {
                if (cpp_found && !ex.stage_ran) {
                    snprintf(detail, sizeof(detail), "C++ ran %d header stages, Python none", r.rounds_run);
                    fail(F_STAGE_RAN, detail);
                } else if (!cpp_found && ex.stage_ran) {
                    fail(F_STAGE_RAN, "Python ran a header stage, C++ none");
                } else if (ex.stage_ran) {
                    st.busy_groups++;   // a Python burst of this group was dropped by the busy rule of receive() (not a per-candidate decision)
                } else {
                    st.no_python_burst++;
                }
                continue;
            }
            if (!cpp_found) {
                fail(F_FOUND, "Python has a burst, C++ no header stage");
                continue;
            }
            st.found++;
            if (r.rounds_run > 1)
                st.rounds_gt1++;
            // ---- refine of the kept candidate
            if (r.start != ex.start) {
                // The decision variable is start_f against the rounding edge k + 0.5 (start = round(start_f)). Tie (float rule of tie_rule.h): both start_f lie
                // within FLOAT_TIE_REL x |start_f| of the same edge (relative 1e-6, about 4e-3 samples at start_f 4000), and the two start_f agree within the
                // bound 1e-3 sample (measured start_f error: at most 1.8e-4 in PC runs, so a real start_f error stays a failure).
                const double edge = std::floor(std::fmax(r.start_f, ex.start_f)) + 0.5;   // the edge between the two rounded values (they differ by one)
                const double d_cpp = std::fabs(r.start_f - edge), d_py = std::fabs(ex.start_f - edge);
                const double rel = std::fmax(d_cpp, d_py) / std::fmax(std::fabs(r.start_f), 1.0);
                const bool tie = std::fabs(r.start_f - ex.start_f) < 1e-3 && rel < FLOAT_TIE_REL;
                st.ties[T_REFINE_START].record(tie, tie ? rel : 1.0);
                if (!tie) {
                    snprintf(detail, sizeof(detail), "cpp start %lld start_f %.5f round %d, python start %lld start_f %.5f", static_cast<long long>(r.start), r.start_f, r.round,
                             static_cast<long long>(ex.start), ex.start_f);
                    fail(F_REFINE_START, detail);
                } else {
                    st.tie_skipped_groups++;
                }
                continue;
            }
            const double e_sf = std::fabs(r.start_f - ex.start_f), e_cfo = std::fabs(r.cfo_hz - ex.cfo);
            note_err(st, E_START_F, e_sf);
            note_err(st, E_CFO, e_cfo);
            if (e_sf > BOUND_START_F) {
                snprintf(detail, sizeof(detail), "start_f %.6f vs %.6f", r.start_f, ex.start_f);
                fail(F_REFINE_START_F, detail);
            }
            if (e_cfo > BOUND_CFO_HZ) {
                snprintf(detail, sizeof(detail), "cfo %.4f vs %.4f", r.cfo_hz, ex.cfo);
                fail(F_REFINE_CFO, detail);
            }
            // ---- header
            bool header_tie = false;
            if (r.header_taps != ex.header_taps) {
                const bool tie = r.diag.header_tap_margin < PRESS_TIE_REL;
                st.ties[T_TAP_SELECT].record(tie, tie ? r.diag.header_tap_margin : 1.0);
                if (!tie) {
                    snprintf(detail, sizeof(detail), "header taps %d vs %d (tap margin %.3g)", r.header_taps, ex.header_taps, r.diag.header_tap_margin);
                    fail(F_HDR_TAPS, detail);
                } else {
                    header_tie = true;
                }
            }
            if (!header_tie) {
                const double z_err = relative_rms(demod.header_symbols(), py_hdr_z.const_span().slice(0, PY_HDR_Z));
                note_err(st, E_HDR_Z, z_err);
                double margin = 1.0;
                const int32_t tie_kind = header_decision_tie(r.diag, r.header_local, margin);
                if (z_err > BOUND_Z_REL) {
                    // a decision of the header stage within its tie rule: the gain track (and so z, nv, SINR) differs legitimately
                    st.ties[tie_kind >= 0 ? tie_kind : T_STATIC_LOCAL].record(tie_kind >= 0, tie_kind >= 0 ? margin : 1.0);
                    if (tie_kind < 0) {
                        snprintf(detail, sizeof(detail), "header z error %.3g (static/local margin %.3g, global argmax margin %.3g, local ramp margin %.3g, tap margin %.3g, local %d)", z_err,
                                 r.diag.static_local_margin, r.diag.header_global_margin, r.diag.header_ramp_margin, r.diag.header_tap_margin, r.header_local ? 1 : 0);
                        fail(F_HDR_Z, detail);
                    } else {
                        header_tie = true;
                    }
                }
                const double e1 = diff_nan(r.sinr_hdr_train_db, ex.sinr_hdr_train);
                if (e1 > BOUND_SINR_DB && !header_tie) {
                    // the training SINR comes from the first equaliser selection only: a tap-count tie there (margin of the header stage) is the only excuse
                    const bool tie = r.diag.header_tap_margin < PRESS_TIE_REL;
                    st.ties[T_TAP_SELECT].record(tie, tie ? r.diag.header_tap_margin : 1.0);
                    if (!tie) {
                        snprintf(detail, sizeof(detail), "sinr_hdr_train %.5f vs %.5f", r.sinr_hdr_train_db, ex.sinr_hdr_train);
                        fail(F_HDR_SINR, detail);
                    } else {
                        header_tie = true;
                    }
                }
                note_err(st, E_HDR_SINR_TRAIN, e1);
            }
            if (header_tie) {
                st.tie_skipped_groups++;
                continue;
            }
            // header decision and fields
            if (r.header_ok != (ex.hdr_ok != 0)) {
                snprintf(detail, sizeof(detail), "header_ok cpp %d python %d (crc %d)", r.header_ok ? 1 : 0, ex.hdr_ok, r.header.crc_ok ? 1 : 0);
                // a decode flip: classify by the quantiser edges of the header codeword
                double rel = 1.0;
                // the codeword symbols are cw_symbols itself
                int32_t k = 0;
                for (int32_t i = 0; i < HEADER_SYMBOLS_WITH_PILOTS; i++) {
                    if (!is_pilot_position(i, HEADER_SYMBOLS, PILOT_SPACING)) {
                        cw_symbols[k] = demod.header_symbols()[i];
                        cw_nv[k] = demod.header_noise()[i];
                        k++;
                    }
                }
                const bool tie = quantiser_edge_near(cw_symbols.slice(0, HEADER_SYMBOLS), cw_nv.slice(0, HEADER_SYMBOLS), 2, HEADER_CODED_BITS, llr_scratch, rel);
                st.ties[T_DECODE_QUANT_EDGE].record(tie, tie ? rel : 1.0);
                if (!tie)
                    fail(F_HDR_OK, detail);
                else
                    st.tie_skipped_groups++;
                continue;
            }
            st.taps_hdr[r.header_taps]++;
            if (!r.header_ok) {
                st.header_failed++;
                if (r.status != DemodStatus::HEADER_FAILED || ex.status != 1)
                    fail(F_PAY_STATUS, "failed header with a payload status");
                continue;
            }
            st.header_ok++;
            {
                const Header h = r.header;
                char text[CALLSIGN_FIELD_LEN + 1];
                callsign_text(h, Span<char>(text, CALLSIGN_FIELD_LEN + 1));
                char want[9];
                memcpy(want, ex.source, 8);
                want[8] = 0;
                int wl = 8;
                while (wl > 0 && (want[wl - 1] == ' ' || want[wl - 1] == 0))
                    wl--;
                want[wl] = 0;
                const bool same = h.type == ex.hdr[0] && h.version == ex.hdr[1] && h.dest.value() == ex.hdr[2] && h.seq == ex.hdr[3] && h.mode == ex.hdr[4] && h.rate == ex.hdr[5] &&
                                  h.length == ex.hdr[6] && h.ack == ex.hdr[7] && h.sinr == ex.hdr[8] && h.src_ssid.value() == ex.hdr[9] && strcmp(text, want) == 0;
                if (!same)
                    fail(F_HDR_FIELDS, "header fields differ");
                const double e2 = diff_nan(r.sinr_hdr_db, ex.sinr_hdr);
                note_err(st, E_HDR_SINR, e2);
                if (e2 > BOUND_SINR_DB) {
                    snprintf(detail, sizeof(detail), "sinr_hdr %.5f vs %.5f", r.sinr_hdr_db, ex.sinr_hdr);
                    fail(F_HDR_SINR, detail);
                }
            }
            // ---- payload
            const bool cpp_pay = r.status == DemodStatus::PAYLOAD_DECODED;
            if (!ex.has_pay) {
                if (ex.status == 2) {
                    st.truncated++;
                    if (r.status != DemodStatus::PAYLOAD_TRUNCATED)
                        fail(F_PAY_STATUS, "Python truncated, C++ not");
                } else if (r.has_payload) {
                    fail(F_PAY_STATUS, "C++ announces a payload, Python has none");
                } else {
                    st.header_only++;
                    if (r.status != DemodStatus::HEADER_ONLY)
                        fail(F_PAY_STATUS, "header-only status");
                }
                continue;
            }
            if (!cpp_pay) {
                if (r.status == DemodStatus::PAYLOAD_TOO_LONG)
                    st.too_long++;
                snprintf(detail, sizeof(detail), "Python decoded a payload, C++ status %s", status_name(r.status));
                fail(F_PAY_STATUS, detail);
                continue;
            }
            st.payload_decoded++;
            if (r.n_codewords != ex.n_cw) {
                fail(F_PAY_NCW, "codeword count");
                continue;
            }
            // clock grid: the first minimum of the Python costs against the C++ argmin
            bool pay_tie = false;
            double cost_err = 0.0;
            int32_t best_py = -1;
            const bool py_has_costs = !std::isnan(ex.costs[0]);
            if (py_has_costs) {
                st.clock_searched++;
                for (int32_t i = 0; i < CLOCK_GRID_POINTS; i++) {
                    cost_err = std::fmax(cost_err, tie_relative_difference(r.clock_costs[i], ex.costs[i]));
                    if (best_py < 0 || ex.costs[i] < ex.costs[best_py])
                        best_py = i;
                }
                note_err(st, E_COST, cost_err);
            }
            if (py_has_costs != (r.clock_best >= 0)) {
                fail(F_CLOCK_ARGMIN, "clock search done in only one of the two");
                continue;
            }
            // A decision inside the 13 cost evaluations (training tap count 1 / 3, ramp argmax of the gain tracker) within its tie rule changes single costs by far more
            // than the float32 error (1 % seen): the argmin and the sample-clock estimate are then not compared. The costs themselves differ by up to 2e-4 relative away
            // from the optimum (PRESS of a badly matched equaliser is ill-conditioned): that is not a failure, only the argmin and the estimate are compared.
            double cost_margin = 1.0;
            const int32_t cost_kind = py_has_costs ? clock_cost_tie(r.diag, cost_margin) : -1;
            const bool clock_mismatch = py_has_costs && (r.clock_best != best_py || std::fabs(r.sfo_ppm - ex.sfo) > BOUND_SFO_PPM);
            if (clock_mismatch && cost_kind >= 0) {
                st.ties[T_CLOCK_COST].record(true, cost_margin);
                pay_tie = true;
            } else if (py_has_costs && r.clock_best != best_py) {
                const bool tie = classify_clock_grid_argmin(r.clock_best, best_py, Span<const double>(ex.costs, 13), 2.0 * cost_err, st.ties[T_CLOCK_ARGMIN]);
                if (!tie) {
                    snprintf(detail, sizeof(detail), "argmin cpp %d python %d (cost error %.3g, cost decision margins: tap %.3g, ramp %.3g)", r.clock_best, best_py, cost_err,
                             r.diag.clock_tap_margin, r.diag.clock_ramp_margin);
                    fail(F_CLOCK_ARGMIN, detail);
                    continue;
                }
                pay_tie = true;
            }
            if (!pay_tie) {
                const double e_sfo = std::fabs(r.sfo_ppm - ex.sfo);
                note_err(st, E_SFO, e_sfo);
                if (e_sfo > BOUND_SFO_PPM) {
                    // flat costs: the parabola vertex amplifies the cost differences; allowed up to 1.5 x the first-order propagation of the measured differences
                    const double allowed = 1.5 * parabola_sensitivity(Span<const double>(ex.costs, 13), Span<const double>(r.clock_costs, CLOCK_GRID_POINTS), best_py);
                    const bool tie = py_has_costs && e_sfo <= allowed;
                    st.ties[T_CLOCK_PARABOLA].record(tie, tie ? e_sfo / RX_SFO_STEP_PPM : 1.0);
                    if (!tie) {
                        snprintf(detail, sizeof(detail), "sfo %.5f vs %.5f (parabola propagation of the cost differences: %.3g ppm)", r.sfo_ppm, ex.sfo, allowed);
                        fail(F_SFO, detail);
                    } else {
                        pay_tie = true;
                    }
                }
            }
            if (!pay_tie && r.payload_taps != ex.taps) {
                const bool tie = r.diag.tap_margin < PRESS_TIE_REL;
                st.ties[T_TAP_SELECT].record(tie, tie ? r.diag.tap_margin : 1.0);
                if (!tie) {
                    snprintf(detail, sizeof(detail), "payload taps %d vs %d (tap margin %.3g)", r.payload_taps, ex.taps, r.diag.tap_margin);
                    fail(F_PAY_TAPS, detail);
                } else {
                    pay_tie = true;
                }
            }
            if (!pay_tie && r.payload_half != ex.half) {
                const bool tie = r.diag.half_margin < FLOAT_TIE_REL;
                st.ties[T_HALF_WINDOW].record(tie, tie ? r.diag.half_margin : 1.0);
                if (!tie) {
                    snprintf(detail, sizeof(detail), "half window %d vs %d (half margin %.3g)", r.payload_half, ex.half, r.diag.half_margin);
                    fail(F_PAY_HALF, detail);
                } else {
                    pay_tie = true;
                }
            }
            if (pay_tie) {
                st.tie_skipped_groups++;
                continue;
            }
            st.taps_pay[r.payload_taps]++;
            {
                // nv / SINR / z beyond their bounds: explained when a decision of the payload chain (hidden: the first training's tap count, the first tracking's half
                // window or ramp argmax, which the compared values do not show) is within its tie rule; else a failure of the kind of the value
                double dec_margin = 1.0;
                const int32_t dec_kind = payload_decision_tie(r.diag, dec_margin);
                bool dec_tie = false;
                auto value_fail = [&](FailKind kind, const char* text) {
                    if (dec_kind >= 0) {
                        if (!dec_tie)
                            st.ties[dec_kind].record(true, dec_margin);   // once per group
                        dec_tie = true;
                    } else {
                        st.ties[T_TAP_SELECT].record(false, 1.0);
                        fail(kind, text);
                    }
                };
                const double e_nv = tie_relative_difference(r.payload_nv, ex.nv0);
                note_err(st, E_PAY_NV, e_nv);
                if (e_nv > BOUND_NV_REL) {
                    snprintf(detail, sizeof(detail), "nv %.6g vs %.6g", r.payload_nv, ex.nv0);
                    value_fail(F_PAY_NV, detail);
                }
                const double e3 = diff_nan(r.sinr_pay_train_db, ex.sinr_train), e4 = diff_nan(r.sinr_pay_pilot_db, ex.sinr_pilot);
                note_err(st, E_PAY_SINR_TRAIN, e3);
                note_err(st, E_PAY_SINR_PILOT, e4);
                if (e3 > BOUND_SINR_DB || e4 > BOUND_SINR_DB) {
                    snprintf(detail, sizeof(detail), "sinr train %.5f vs %.5f, pilot %.5f vs %.5f", r.sinr_pay_train_db, ex.sinr_train, r.sinr_pay_pilot_db, ex.sinr_pilot);
                    value_fail(F_PAY_SINR, detail);
                }
                if (ex.nz > 0 && demod.payload_symbols().size() == ex.nz) {
                    const double z_err = relative_rms(demod.payload_symbols(), py_pay_z.const_span().slice(0, ex.nz));
                    note_err(st, E_PAY_Z, z_err);
                    if (z_err > BOUND_Z_REL) {
                        snprintf(detail, sizeof(detail), "payload z error %.3g", z_err);
                        value_fail(F_PAY_Z, detail);
                    }
                }
                if (dec_tie) {
                    st.tie_skipped_groups++;   // the decode below is not compared: its input differs legitimately
                    continue;
                }
            }
            // payload decision: cw_ok, bytes of the passing codewords, flags, SINR
            auto layout = payload_layout(r.header.length, r.header.mode);
            bool decode_bad = false;
            int32_t user_offset = 0;
            for (int32_t cw = 0; cw < r.n_codewords && layout.has_value(); cw++) {
                const int32_t user_bytes = layout.value().bytes[cw] - CRC_BYTES;
                st.codewords++;
                st.codewords_ok += r.cw_ok[cw] ? 1 : 0;
                if ((r.cw_ok[cw] != 0) != (ex.cw_ok[cw] != 0)) {
                    decode_bad = true;
                } else if (r.cw_ok[cw] != 0) {
                    st.user_bytes_compared += user_bytes;
                    if (memcmp(demod.user().data() + user_offset, py_user.data() + user_offset, static_cast<size_t>(user_bytes)) != 0)
                        decode_bad = true;
                } else {
                    st.cw_mismatch_both_fail++;   // both fail: the unreliable bytes are not compared
                }
                user_offset += user_bytes;
            }
            if (!layout.has_value())
                fail(F_PAY_NCW, "payload_layout failed on the accepted header");
            if (decode_bad || (r.payload_ok != (ex.pay_ok != 0))) {
                // classify by the quantiser edges of the codewords that differ
                bool tie = false;
                double rel = 1.0;
                int32_t sym_off = 0;
                int32_t data_pos = 0;
                const int32_t bps = MODE_BITS_PER_SYMBOL[r.header.mode];
                const int32_t block = static_cast<int32_t>(demod.payload_symbols().size());
                for (int32_t cw = 0; cw < r.n_codewords && layout.has_value(); cw++) {
                    const int32_t ns = layout.value().symbols[cw];
                    int32_t k = 0;
                    while (k < ns && data_pos < block) {
                        if (!is_pilot_position(data_pos, layout.value().n_data, PILOT_SPACING)) {
                            cw_symbols[k] = demod.payload_symbols()[data_pos];
                            cw_nv[k] = demod.payload_noise()[data_pos];
                            k++;
                        }
                        data_pos++;
                    }
                    sym_off += ns;
                    if ((r.cw_ok[cw] != 0) != (ex.cw_ok[cw] != 0) || decode_bad) {
                        double r1 = 1.0;
                        if (quantiser_edge_near(cw_symbols.slice(0, ns), cw_nv.slice(0, ns), bps, layout.value().coded[cw], llr_scratch, r1)) {
                            tie = true;
                            rel = r1;
                        }
                    }
                }
                st.ties[T_DECODE_QUANT_EDGE].record(tie, tie ? rel : 1.0);
                if (!tie) {
                    snprintf(detail, sizeof(detail), "payload_ok cpp %d python %d, cw_ok bitmap cpp 0x%04x", r.payload_ok ? 1 : 0, ex.pay_ok, r.bitmap);
                    fail(decode_bad ? F_CW_OK : F_PAYLOAD_OK, detail);
                } else {
                    st.tie_skipped_groups++;
                }
                continue;
            }
            const double e5 = diff_nan(r.sinr_pay_db, ex.sinr_pay);
            note_err(st, E_PAY_SINR, e5 == HUGE_VAL ? 0.0 : e5);
            if (e5 > BOUND_SINR_DB) {
                snprintf(detail, sizeof(detail), "sinr_pay %.5f vs %.5f", r.sinr_pay_db, ex.sinr_pay);
                fail(F_SINR_PAY, detail);
            }
            if (verbose && group_bad)
                printf("DETAIL case=%lld group=%d mode=%d rate=%d length=%d status=%d\n", static_cast<long long>(id), g, r.header.mode, r.header.rate, r.header.length,
                       static_cast<int>(r.status));
        }
        if (bad)
            st.bad_cases++;
    }
    fclose(f);
    printf("RESULT {\"cases\": %ld, \"bad_cases\": %ld, \"errors\": %ld, \"groups\": %ld, \"skipped_python_error\": %ld, \"python_error_cpp_status\": %ld, \"python_error_cpp_other\": %ld, \"busy_groups\": %ld, ", st.cases, st.bad_cases, st.errors,
           st.groups, st.skipped_python_error, st.python_error_cpp_status, st.python_error_cpp_other, st.busy_groups);
    printf("\"python_error_cpp_by_status\": {");
    for (int k = 0; k < N_STATUS; k++)
        printf("%s\"%s\": %ld", k ? ", " : "", status_name(static_cast<DemodStatus>(k)), st.python_error_by_status[k]);
    printf("}, \"fails\": {");
    for (int k = 0; k < F_COUNT; k++)
        printf("%s\"%s\": %ld", k ? ", " : "", FAIL_NAMES[k], st.fails[k]);
    printf("}, \"ties\": {");
    for (int k = 0; k < T_COUNT; k++)
        printf("%s\"%s\": [%ld, %.3g, %ld]", k ? ", " : "", TIE_NAMES[k], st.ties[k].ties, st.ties[k].max_rel, st.ties[k].fails);
    printf("}, \"max_errors\": {");
    for (int k = 0; k < E_COUNT; k++)
        printf("%s\"%s\": %.6g", k ? ", " : "", ERR_NAMES[k], st.max_err[k]);
    printf("}, \"counts\": {\"found\": %ld, \"header_ok\": %ld, \"header_failed\": %ld, \"header_only\": %ld, \"payload_decoded\": %ld, \"truncated\": %ld, \"codewords\": %ld, "
           "\"codewords_ok\": %ld, \"user_bytes_compared\": %ld, \"clock_searched\": %ld, \"no_python_burst\": %ld, \"too_long\": %ld, \"cw_both_fail\": %ld, \"tie_skipped_groups\": %ld, "
           "\"rounds_gt1\": %ld, \"hdr_taps\": [%ld, %ld, %ld, %ld, %ld, %ld, %ld, %ld, %ld, %ld], \"pay_taps\": [%ld, %ld, %ld, %ld, %ld, %ld, %ld, %ld, %ld, %ld]}}\n",
           st.found, st.header_ok, st.header_failed, st.header_only, st.payload_decoded, st.truncated, st.codewords, st.codewords_ok, st.user_bytes_compared, st.clock_searched,
           st.no_python_burst, st.too_long, st.cw_mismatch_both_fail, st.tie_skipped_groups, st.rounds_gt1, st.taps_hdr[0], st.taps_hdr[1], st.taps_hdr[2], st.taps_hdr[3], st.taps_hdr[4],
           st.taps_hdr[5], st.taps_hdr[6], st.taps_hdr[7], st.taps_hdr[8], st.taps_hdr[9], st.taps_pay[0], st.taps_pay[1], st.taps_pay[2], st.taps_pay[3], st.taps_pay[4], st.taps_pay[5],
           st.taps_pay[6], st.taps_pay[7], st.taps_pay[8], st.taps_pay[9]);
    long total_fail = 0;
    for (int k = 0; k < F_COUNT; k++)
        total_fail += st.fails[k];
    return (st.bad_cases == 0 && total_fail == 0) ? 0 : 1;
}
