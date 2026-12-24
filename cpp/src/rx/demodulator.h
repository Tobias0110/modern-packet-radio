// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Demodulator core of the frame v1 receiver for ONE burst candidate (task 0075 item 3b, last part): the C++ counterpart of analysis/rx_v1.py
// header_stage, payload_stage and the per-candidate part of receive() / _finish(), in the order of the Python code:
//   per ambiguity round (up to AMBIGUITY_CELLS = 3 cells of the candidate, best first, the rounds stop at a header with a valid CRC and VERSION):
//     refine (rx/refine.h) -> header stage (segment, derotation, 513-tap matched filter, positions, regressors, equaliser trained on the
//     preamble, pilot pass: static gain + retraining, header gain + noise, normalise) -> header decode (rx/header_decode.h);
//   header accepted and a payload announced:
//     payload stage (derotation + matched filter at the payload rate, clock grid (rx/clock_grid.h), regressors at the corrected spacing,
//     equaliser trained on the training sequence with the tap counts 1 and 3, pilot gain + noise (rx/tracking.h), retraining on training +
//     pilots, then either second tracking + normalise (V3b off, the Python default) or the windowed pilot-aided equaliser V3b (rx/v3b.h, default RX_EQ_V3B_DEFAULT)) -> batch payload decode (rx/payload_decode.h) -> SINR figures.
// The pieces with state + advance form keep it inside: the matched-filter stream goes into the ClockGrid block by block (advance), the pilots
// into the PilotTracker (advance), the result methods are called once per burst. Whole-burst (batch) form at this level: demodulate() gets the
// recording and the candidate and returns the finished burst.
//
// Stream: `y` holds the 226.4 kS/s baseband from the absolute input index y0 on (batch use: y0 = 0); candidate positions are absolute.
// The derotation phase is computed from the ABSOLUTE index (double, anchored every block), as in rx/refine.h.
// Matched filter: fast convolution (overlap-save with the project FFT, float32, rx/matched_filter.h; the direct sum mf_direct is the specification) over
// exactly the outputs the later stages read; outside the segment [lo, hi) the derotated signal is zero, like the zero padding of
// fftconvolve(..., "same") in Python. The derotation stays in double and is cast to float32 into the FFT block.
// Memory: everything is sized in create() (max_payload_samples = the longest payload segment, pad included); no allocation afterwards. The
// matched-filter stream of the payload segment exists once (inside the ClockGrid store, or in a small own buffer for bursts below
// RX_SFO_MIN_PILOTS pilots). Total for create(DEMOD_DEFAULT_PAYLOAD_SAMPLES): see Demodulator::memory_bytes().
// Deviations and interpretations: docs/cpp-port/review-package-0075.md.
#ifndef MODEM_RX_DEMODULATOR_H
#define MODEM_RX_DEMODULATOR_H

#include <complex>
#include <cstdint>

#include "base/buffer.h"
#include "base/span.h"
#include "base/stage_timing.h"
#include "fec/codeword_encoder.h"
#include "forward.h"
#include "frame/header.h"
#include "modem_constants.h"
#include "rx/clock_grid.h"
#include "rx/header_decode.h"
#include "rx/matched_filter.h"
#include "rx/payload_decode.h"
#include "rx/refine.h"
#include "rx/tracking.h"
#include "rx/v3b.h"

namespace modem {

// THE SWITCH of the DC regressor (task 0092 A (b)) for a new Demodulator: the receiver's residual DC inside a burst, one complex regressor (exp(-j 2 pi cfo t / FS))
// in the payload retraining with the leave-one-out choice of eq_train_select_column; when chosen, every later regressor row is cleaned of it (rx_v1.payload_stage
// with DC_FIT). The Python receiver's own default is analysis/rx_v1.py DC_FIT; a running instance is switched by set_dc_fit().
static constexpr bool RX_DC_FIT_DEFAULT = true;

static constexpr int32_t DEMOD_AMBIGUITY_CELLS = 3;              // rx_v1_sync.AMBIGUITY_CELLS = SEARCH_MAX_CELLS
static constexpr int32_t DEMOD_DEFAULT_PAYLOAD_SAMPLES = 3 * 226400 + 2 * RX_PAD + 64;   // max_burst_air_s 3 s (ADR 0026) with the padding
static constexpr int32_t DEMOD_MF_FFT[3] = {1024, 2048, 2048};   // FFT size of the matched filter at 8 / 16 / 32 samples per symbol (129 / 257 / 513 taps): 896 / 1792 / 1536 outputs per block
static constexpr int32_t DEMOD_MF_BLOCK_MAX = 1792;              // the largest number of matched-filter outputs of one block
static constexpr int32_t DEMOD_REG_BLOCK = 256;                  // rows of regressors per block of the equaliser output
static constexpr int32_t DEMOD_SHORT_SAMPLES = 20000;            // payload segment of a burst below RX_SFO_MIN_PILOTS pilots (at most 16 922 samples: mode 2, length 78, rate 2, the Q-d enumeration of demodulator.test.cpp)

// Success: HEADER_ONLY and PAYLOAD_DECODED (the burst was demodulated as far as it goes; cw_ok / payload_ok say what passed). All other values
// are outcomes without a usable (complete) burst. One value per cause (task 0089 A.3, reply-20261208 answer 5: no reason field, no shared value): the
// former HEADER_NOT_DECODABLE is split into the two header causes, the former PAYLOAD_NOT_DECODABLE into the three payload causes. The numbers are the
// status byte of modem_server's events (docs/cpp-port/modem-server-protocol.md); values 0-6 are unchanged.
enum class DemodStatus : uint8_t {
    NO_HEADER,                   // no candidate cell gave a header stage (refine or segment outside the stream), and no round ran into one of the two header causes below
    HEADER_FAILED,               // a header stage ran, the kept header has no valid CRC / version (status "header")
    HEADER_ONLY,                 // header accepted, no payload announced
    PAYLOAD_TRUNCATED,           // header accepted, the payload segment is not inside the stream (status "truncated")
    PAYLOAD_TOO_LONG,            // header accepted, the payload segment is longer than this instance was created for (Python has no such limit)
    PAYLOAD_BAD_FIELDS,          // header accepted but its rate index or length cannot be demodulated (Python would raise)
    PAYLOAD_DECODED,             // payload stage and decode ran (cw_ok tells which codewords passed)
    HEADER_EQ_NOT_TRAINABLE,     // no header kept; at least one round's header stage could not train its equaliser (preamble training or pilot retraining; rounds_eq_not_trainable > 0)
    HEADER_POSITIONS_OUTSIDE,    // no header kept; no round reached the equaliser training, at least one round's regressor positions left the filtered range (Q-g; rounds_positions_outside > 0)
    PAYLOAD_EQ_NOT_TRAINABLE,    // header accepted; the payload stage's equaliser training or retraining could not be trained
    PAYLOAD_CLOCK_NOT_ESTIMABLE, // header accepted; the clock grid could not evaluate any grid point (ClockGridStatus::NOT_ESTIMABLE)
    PAYLOAD_POSITIONS_OUTSIDE    // header accepted; the payload stage's regressor positions (clock grid, or the rows at the estimated clock) left the filtered stream (Q-g)
};

const char* status_name(DemodStatus status);
bool status_succeeded(DemodStatus status);

// The payload stage's size checks (task 0087 A.2; Q-c and Q-d of review package 0085 section 2.5, statuses in task 0086, `fatal` since reading B1 of
// style guide 4.6: both sides come from the received header length by the same formulas, so no received value makes them fail; the layout sweep and the
// short-burst test of demodulator.test.cpp run through every mode, rate and length). Free functions so that each abort has a test of its own.
//   require_pilot_room: the pilot list holds `max_pilots` entries; called BEFORE the write of entry `npil` (style guide 4.6: a check that guards memory
//   comes before the access).
//   require_pilot_count: the pilot positions found in a block of `block` symbols with `n_data` data symbols are `block - n_data` (pilot_block_length and
//   is_pilot_position are the same layout).
//   require_short_segment: a burst below RX_SFO_MIN_PILOTS pilots has its matched-filter stream in the short buffer of DEMOD_SHORT_SAMPLES samples; `length`
//   is the payload segment.
void require_pilot_room(int32_t npil, int32_t max_pilots);
void require_pilot_count(int32_t block, int32_t n_data, int32_t npil);
void require_short_segment(int32_t npil, int32_t length);

// The payload segment of a burst whose first training symbol is at sample `p0` (relative to the start of y), n_symbols symbols of sps samples long (the
// 1e-4 is the sample-clock margin of +-90 ppm): the samples [lo, hi) the payload stage filters, RX_PAD on each side. The one definition of the formula:
// payload_stage and the short-burst test use it.
struct PayloadSegment {
    int64_t lo;
    int64_t hi;
};
PayloadSegment payload_segment(double p0, int32_t n_symbols, int32_t sps);

// The stream sample after the last one payload_stage reads of a burst whose first training symbol is at sample `p0`: payload_segment(p0, n_symbols, sps).hi. The
// full decode of a burst needs the stream up to exactly this end (fed up to it the burst decodes, one sample less gives PAYLOAD_TRUNCATED; pinned by a test in
// demodulator.test.cpp); a caller that hands a burst over to the decode waits for burst_read_end() below. The one definition: payload_stage uses the same segment.
int64_t payload_read_end(double p0, int32_t n_symbols, int32_t sps);

// Smallest relative margin of the discrete decisions of one demodulate() call (diagnostics for the tie rule of the differential checker;
// only filled when set_diagnostics(true): they cost extra PRESS evaluations). margin = |decision variable - alternative| / max(|.|, |.|); 1e9 = the decision did not occur.
struct DemodDiagnostics {
    double tap_margin;           // payload stage, equaliser tap-count selections (2 trainings): smallest relative PRESS gap between the chosen count and any other
    double header_tap_margin;    // the same for the 2 trainings of the header stage of the kept round
    double clock_margin;         // clock grid: relative gap of the lowest cost to the next lowest
    double half_margin;          // pilot tracker half window (payload, both calls): smallest |loo / (best (1 + tol)) - 1| of a candidate
    double static_local_margin;  // header gain: |vl - ratio vg| / max
    double header_global_margin; // header gain, static model: argmax of the 2001-value ramp grid, (peak - runner-up) / peak (both trackings of the header stage)
    double header_ramp_margin;   // header gain, local regression: argmax of the float32 ramp spectrum (header_track)
    double clock_tap_margin;     // the 13 cost evaluations of the clock grid: smallest PRESS gap of their 1 / 3 tap selection
    double clock_ramp_margin;    // the 13 cost evaluations of the clock grid: smallest ramp spectrum argmax margin
    double pay_ramp_margin;      // payload gain tracking (2 calls): smallest ramp spectrum argmax margin
};

struct BurstResult {
    DemodStatus status;
    int32_t round;                 // cell index of the kept candidate (-1 when none)
    int32_t rounds_run;            // rounds whose header stage ran
    int32_t rounds_eq_not_trainable;   // rounds whose header stage could not train its equaliser (not counted in rounds_run)
    int32_t rounds_positions_outside;  // rounds whose header-stage regressor positions left the filtered range (Q-g; not counted in rounds_run)
    int64_t start;                 // refine of the kept candidate
    double start_f;
    double cfo_hz;
    Header header;                 // kept header (also when its CRC failed); defaults when no header stage ran
    bool header_ok;                // crc_ok and version == VERSION
    int32_t header_taps;
    bool header_local;             // header gain: local regression chosen
    double header_nv;              // equaliser units
    double sinr_hdr_train_db;      // NaN when not defined (Python db())
    double sinr_hdr_db;            // NaN unless the header is accepted
    bool has_payload;              // the header announces a payload
    int32_t n_codewords;
    int32_t user_bytes;
    bool payload_ok;               // every codeword CRC passed
    uint8_t cw_ok[MAX_CODEWORDS];
    uint16_t bitmap;
    int32_t n_erased;              // codewords without usable soft information (their cw_ok is 0)
    double sfo_ppm;
    int32_t payload_half;
    int32_t payload_taps;
    double payload_nv;             // equaliser units
    double sinr_pay_train_db;
    double sinr_pay_pilot_db;
    double sinr_pay_db;            // NaN unless every codeword passed
    int64_t burst_samples;         // rx_v1.burst_samples(header): from the first preamble peak to the last symbol peak (0 when the header is not accepted)
    int32_t clock_best;            // first minimum of the grid (-1 when skipped)
    double clock_costs[CLOCK_GRID_POINTS];   // NaN when skipped
    DemodDiagnostics diag;
    bool succeeded() const { return status_succeeded(status); }
};

// The stream length the full decode of the burst of a header result needs (Matthias, reply-20261212 answer 3: the one definition, next to payload_segment;
// task 0092 M.1 moved it here from cpp/tools/rx_chain.h): payload_read_end of the payload's first training symbol (start_f + the header rows at BASE_SPS) for
// the burst's remaining burst_samples - header symbols at one sample each (burst_samples - header = (TRAIN_LEN + block) x sps, so the product is the stage's),
// and at least start + burst_samples + RX_PAD (a header-only result: the header's end and the pad).
int64_t burst_read_end(const BurstResult& r);

class Demodulator {
public:
    // max_payload_samples: the longest payload segment (hi - lo of payload_stage, 2 RX_PAD included) this instance accepts; the default is a 3 s burst.
    // Errors: out of memory, max_payload_samples below 4096.
    static ErrorOr<Demodulator> create(int32_t max_payload_samples = DEMOD_DEFAULT_PAYLOAD_SAMPLES);
    Demodulator(Demodulator&& other);
    Demodulator(const Demodulator&) = delete;
    Demodulator& operator=(const Demodulator&) = delete;
    Demodulator& operator=(Demodulator&&) = delete;

    // rx_v1.receive() for one candidate group (the cells of one detect() candidate) of the recording y. Errors: failures of the call (none is known
    // to be reachable from received data). A degenerate equaliser or clock grid, or regressor positions outside the filtered segment, are the
    // statuses HEADER_EQ_NOT_TRAINABLE / HEADER_POSITIONS_OUTSIDE (the burst's header status: see demodulate() in the .cpp) and PAYLOAD_EQ_NOT_TRAINABLE /
    // PAYLOAD_CLOCK_NOT_ESTIMABLE / PAYLOAD_POSITIONS_OUTSIDE; the pilot layout and the short-burst segment of a header
    // length are impossible by construction and abort (task 0087 A.2, require_* above).
    ErrorOr<BurstResult> demodulate(Span<const std::complex<float>> y, int64_t y0, const SearchCandidate& candidate);

    // Comparison hooks (porting guide 3): valid until the next demodulate().
    Span<const std::complex<float>> header_symbols() const { return m_r.kept_zt; }       // tracked header symbols of the kept candidate (196)
    Span<const float> header_noise() const { return m_r.kept_nv; }                          // their noise variances (196)
    Span<const std::complex<float>> payload_symbols() const { return m_r.pay_zt.slice(0, m_pay_n); }   // tracked symbols of the payload block (data and pilots)
    Span<const float> payload_noise() const { return m_r.pay_nv.slice(0, m_pay_n); }
    Span<const uint8_t> user() const { return m_r.user.slice(0, m_user_n); }                 // user bytes of the last payload (also of failed codewords)

    void set_diagnostics(bool on) {
        m_diagnostics = on;
        m_grid.set_diagnostics(on);
    }
#ifdef MODULE_STAGE_TIMING
    // Stage timers (base/stage_timing.h; debug builds only, task 0076 item 3): install a clock on the returned object, reset() it, call demodulate(), read the
    // exclusive times per stage. The object belongs to this Demodulator (its address changes when the Demodulator is moved: do not keep the reference).
    StageTimers& stage_timers() { return m_stage_timers; }
#endif
    // V3b equaliser (rx/v3b.h) on / off for the next demodulate() calls; a new instance starts with RX_EQ_V3B_DEFAULT. Off = the receiver of the Python default
    // (second gain tracking, bit-identical to before V3b); the differential checker against the Python default sets it off.
    void set_v3b(bool on) { m_v3b_on = on; }
    bool v3b_enabled() const { return m_v3b_on; }
    // DC regressor (task 0092 A (b)) on / off for the next demodulate() calls; a new instance starts with RX_DC_FIT_DEFAULT
    void set_dc_fit(bool on) { m_dc_fit_on = on; }
    bool dc_fit_enabled() const { return m_dc_fit_on; }
    // the DC the last payload stage removed from its regressor rows (matched-filter domain; 0 when the regressor was not chosen); comparison hook
    std::complex<double> payload_dc() const { return m_dc_c; }
    int32_t max_payload_samples() const { return m_max_samples; }
    int64_t memory_bytes() const { return m_memory; }

private:
    struct Parts {   // the members that create() builds, moved into the object
        Refiner refiner;
        HeaderDecoder header_decoder;
        PayloadDecoder payload_decoder;
        PilotTracker tracker;
        V3bEqualizer v3b;
        ClockGrid grid;
        CodewordEncoder encoder;
        MatchedFilter mf8, mf16, mf32;   // plain RRC at the three payload rates (mf32 also serves the header stage)
    };
    struct Regions {   // typed views into the arena (carve())
    Span<std::complex<float>> mf_chunk;                     // DEMOD_MF_BLOCK_MAX outputs
    Span<std::complex<float>> preamble, hdr_ref;          // known header symbols: preamble (64), header pilot values (14)
    Span<int32_t> hdr_pil;                                  // header pilot positions in the 196-symbol block
    Span<std::complex<float>> hdr_mf, hdr_R, hdr_T, hdr_z, hdr_gain, hdr_zpil, hdr_zt, hdr_b;
    Span<float> hdr_nv;
    Span<double> hdr_pos;
    Span<std::complex<float>> kept_zt;                      // tracked header symbols of the kept candidate
    Span<float> kept_nv;
    Span<uint8_t> kept_bits;                                // decoded header info bits of the kept candidate (HEADER_INFO_BITS)
    Span<std::complex<float>> short_mf;                        // matched-filter stream of a payload below RX_SFO_MIN_PILOTS pilots
    Span<std::complex<float>> Rt, Rk, Rblock, pay_z, pay_gain, pay_zt, zpil, ref, btrain, known, known_data;
    Span<float> pay_nv;
    Span<int32_t> pil;
    Span<double> pos_t, pos_block;
    Span<std::complex<double>> dc_col;
    Span<uint8_t> user, coded;
    };
    Demodulator(Parts&& parts, Buffer<uint8_t>&& arena, const Regions& regions, int32_t max_samples, int32_t max_block, int32_t max_pilots, int64_t memory);
    // Carves the scratch regions out of `base` (an empty span: only measures); returns the bytes used. One arena instead of 40 buffers: the sizes are listed once.
    static ptrdiff_t carve(Regions& r, Span<uint8_t> base, int32_t max_block, int32_t max_pilots);

    // matched filter of the derotated window [lo, lo + length): the outputs first .. first + out.size() - 1 into out (zero padding outside the window)
    MatchedFilter& mf_for(int32_t sps_index) { return sps_index == 0 ? m_mf8 : (sps_index == 1 ? m_mf16 : m_mf32); }
    void matched_filter(Span<const std::complex<float>> y, int64_t y0, int64_t lo, int32_t length, double cfo_hz, int32_t sps_index, int32_t first,
                        Span<std::complex<float>> out);
    // rx_v1.header_stage; false = None; the tracked symbols go to m_hdr_zt / m_hdr_nv. `stopped` tells why false was returned: NO_HEADER (the
    // segment is outside the stream), HEADER_POSITIONS_OUTSIDE (the regressor positions leave the filtered range) or HEADER_EQ_NOT_TRAINABLE (an
    // equaliser training of the stage is NOT_TRAINABLE); it is NO_HEADER when the stage ran
    ErrorOr<bool> header_stage(Span<const std::complex<float>> y, int64_t y0, double start_f, double cfo_hz, double& sinr_train_db, int32_t& taps, HeaderTrack& track,
                               DemodStatus& stopped);
    // rx_v1.payload_stage for an accepted header; false = the stage stopped with the outcome in `stopped` (PAYLOAD_TRUNCATED, PAYLOAD_TOO_LONG,
    // PAYLOAD_EQ_NOT_TRAINABLE, PAYLOAD_CLOCK_NOT_ESTIMABLE, PAYLOAD_POSITIONS_OUTSIDE)
    ErrorOr<bool> payload_stage(Span<const std::complex<float>> y, int64_t y0, double start_f, double cfo_hz, int32_t sps_index, int32_t n_data, int32_t bits_per_symbol,
                                BurstResult& out, DemodStatus& stopped);
    // the V3b end of payload_stage (after the retraining): ramp, solve, data rows, hand-over; false = stopped with `stopped` (PAYLOAD_EQ_NOT_TRAINABLE)
    ErrorOr<bool> payload_v3b(Span<const std::complex<float>> mf, double a, double step, int32_t sps, int32_t npil, int32_t block, double nv_train, int32_t taps,
                              Span<const std::complex<double>> w, BurstResult& out, DemodStatus& stopped);
    // the regressors of the rows row0 + r0 .. row0 + r0 + nb - 1 at (a + step row) into m_r.Rblock (nb <= DEMOD_REG_BLOCK); the first part of equalise_rows
    ErrorOr<void> block_regressors(Span<const std::complex<float>> mf, double a, double step, int32_t sps, int32_t row0, int32_t r0, int32_t nb);
    // z[0 .. z.size()) = regressors at (a + step (row0 + i)) with the weights w, in blocks of DEMOD_REG_BLOCK rows
    ErrorOr<void> equalise_rows(Span<const std::complex<float>> mf, double a, double step, int32_t sps, int32_t row0, Span<const std::complex<double>> w,
                                Span<std::complex<float>> z);
    // the same rows with the V3b taps (m_v3b after a successful solve): z = m_v3b.apply of every block
    ErrorOr<void> equalise_rows_v3b(Span<const std::complex<float>> mf, double a, double step, int32_t sps, int32_t row0, Span<std::complex<float>> z);
    // task 0092 A (b): the DC c of the retraining's DC weight d (m_dc_c, m_dc_w), and the subtraction of it from the regressor rows at the positions pos
    void dc_from_weight(std::complex<double> d, Span<const std::complex<double>> w, double wdc, int32_t step);
    void dc_clean(Span<std::complex<float>> rows, Span<const double> pos, int32_t step) const;
    void note_half_margin();
    void note_tap_margin(Span<const std::complex<float>> matrix, int32_t rows, Span<const std::complex<float>> b, Span<const int32_t> counts, int32_t chosen, double& margin);
    ErrorOr<void> sinr_header(BurstResult& out);   // re-encodes the decoded header bits of the kept round
    ErrorOr<void> sinr_payload(const Header& header, int32_t block, BurstResult& out);

    Refiner m_refiner;
    HeaderDecoder m_header_decoder;
    PayloadDecoder m_payload_decoder;
    PilotTracker m_tracker;
    V3bEqualizer m_v3b;
    ClockGrid m_grid;
    CodewordEncoder m_encoder;
    MatchedFilter m_mf8, m_mf16, m_mf32;
    Buffer<uint8_t> m_arena;
    int32_t m_max_samples, m_max_block, m_max_pilots;
    bool m_diagnostics;
    bool m_v3b_on;
    bool m_dc_fit_on;
    std::complex<double> m_dc_c;   // the DC removed from the payload rows (0: none)
    double m_dc_w;
    int64_t m_memory;
    DemodDiagnostics m_diag;
    double m_round_global_margin, m_round_ramp_margin, m_round_tap_margin;   // argmax margins of the header stage of the round just run (copied to m_diag when the round is kept)
    int32_t m_pay_n, m_user_n;
#ifdef MODULE_STAGE_TIMING
    StageTimers m_stage_timers;
    Nullable<StageTimers> m_timers;   // &m_stage_timers while a demodulate() runs (set at its start: the address survives a move that way)
#endif

    Regions m_r;
};

}  // namespace modem

#endif
