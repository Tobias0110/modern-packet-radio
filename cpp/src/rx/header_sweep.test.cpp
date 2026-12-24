// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Hostile-header sweep (task 0086 item B2): bursts whose header has a valid CRC-16 and arbitrary field values go through Demodulator::demodulate. The
// header bytes and their CRC are written here by hand (not with header_pack, which refuses a callsign byte above 0x7F and a type above 15), so every
// callsign byte 0x00 .. 0xFF, every version, type, mode 0 .. 15, rate 0 .. 3 (and the two unused bits of the mode byte), every class of length value
// (0 .. 65535) and flags set and clear reach the receiver. The payload is random bits at the announced length with the CRC-32 of each codeword right or
// broken; bursts are truncated at every cut-point class (inside the preamble, inside the header, at the header end, inside each codeword, at the burst
// end, one sample short) or silenced from there on, and mixed with noise-only, clipped, silent and DC-only blocks; whole streams of noise, silence,
// DC and a clipped square wave are given random candidates. Every case must give a status: no abort (fatal is active in every build), no Error. For a
// header inside the specification (version 1) on an intact burst the header fields come back exactly, and a payload the receiver can take (mode 0 .. 10,
// rate 0 .. 2, length 5 .. 8000, at most the instance's 3 s) decodes with exactly the codeword results that were sent and the user bytes.
// Seeded and deterministic. Untagged: the default set; `slow`: a larger random set. `--data-trace=1` prints every case before it runs (to name the case
// of an abort). Nothing is transmitted.
#include <cmath>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

#include "base/buffer.h"
#include "fec/bit_packing.h"
#include "fec/codeword_encoder.h"
#include "frame/crc.h"
#include "frame/header.h"
#include "frame/payload.h"
#include "frame/scrambler.h"
#include "modem_constants.h"
#include "rx/demodulator.h"
#include "rx/search.h"
#include "test_framework.h"
#include "tx/burst_stages.h"
#include "tx/pilots.h"
#include "tx/pulse.h"

using namespace modem;
using namespace test_framework;

namespace {

typedef std::complex<float> Cf;

static constexpr int32_t MAX_LENGTH = 8000;    // the longest payload length payload_layout accepts
static constexpr int32_t PAD = 3000;           // samples of noise before and after the burst
static constexpr float NOISE = 0.004f;         // amplitude of the uniform noise added to every stream (as the F1 / F2 test)
static constexpr int32_t MAX_REPORTED = 25;

uint32_t xorshift(uint32_t& s) {
    s ^= s << 13;
    s ^= s >> 17;
    s ^= s << 5;
    return s;
}
float uniform(uint32_t& s) { return static_cast<float>(static_cast<double>(static_cast<int32_t>(xorshift(s))) / 2147483648.0); }
int32_t below(uint32_t& s, int32_t n) { return static_cast<int32_t>(xorshift(s) % static_cast<uint32_t>(n)); }

// ---------------------------------------------------------------- the case

enum class Cut : int32_t { NONE = 0, IN_PREAMBLE, IN_HEADER, HEADER_END, HEADER_TAIL, IN_CODEWORD, BURST_END, ONE_SHORT, SEGMENT_END, COUNT };
const char* const CUT_NAMES[] = {"none", "inside the preamble", "inside the header", "at the header end", "after the header's filter tail", "inside codeword",
                                 "at the burst end", "one sample short",
                                 "near the end of the payload stage's segment"};
enum class Mix : int32_t { NONE = 0, CLIPPED, SILENT_BLOCK, DC_BLOCK, NOISE_BLOCK, SCALED, COUNT };
const char* const MIX_NAMES[] = {"", "clipped", "silent block", "DC block", "noise block", "scaled"};
enum class Stream : int32_t { BURST = 0, NOISE_ONLY, SILENT, DC_ONLY, SQUARE };
const char* const STREAM_NAMES[] = {"burst", "noise only", "silent", "DC only", "clipped square wave"};

struct Case {
    std::string name;
    Stream stream = Stream::BURST;
    uint8_t header[HEADER_BYTES];           // as on the air, CRC-16 included
    bool header_crc_broken = false;
    // the payload actually rendered (a station may announce what it likes; what cannot be rendered is replaced by a renderable one)
    bool render_payload = false;
    int32_t render_length = 0, render_mode = 0, render_rate = 0;
    uint32_t broken_cw = 0;                 // bit i: codeword i is sent with a wrong CRC-32
    Cut cut = Cut::NONE;
    int32_t cut_codeword = 0;
    int32_t cut_offset = 0;                 // SEGMENT_END: samples after the estimated end of payload_stage's segment (hi, RX_PAD included)
    bool cut_zero_fill = false;             // false: the stream ends at the cut; true: zeros from the cut on (full length)
    Mix mix = Mix::NONE;
    int64_t y0 = 0;                         // absolute index of the first sample
    int32_t extra_cells = 0;                // more cells after the true one (random positions and CFOs)
    int32_t jitter = 0;                     // offset of the true cell's n0 (a multiple of 4)
    uint32_t seed = 1;
    bool tiny = false;                      // a stream without a burst of 1 .. 4000 samples (shorter than a header)
};

uint8_t& mode_byte(Case& c) { return c.header[13]; }

Header fields_of(const uint8_t* h) {   // what header_unpack must give (the specification of frame v1, written independently)
    Header f;
    f.type = h[0] >> 4;
    f.version = h[0] & 15;
    for (int32_t i = 0; i < CALLSIGN_FIELD_LEN; i++)
        f.source.bytes[i] = h[1 + i];
    f.dest = AddressHash(static_cast<uint16_t>(h[9] << 8 | h[10]));
    f.seq = static_cast<uint16_t>(h[11] << 8 | h[12]);
    f.mode = h[13] & 15;
    f.rate = (h[13] >> 4) & 3;
    f.length = static_cast<uint16_t>(h[14] << 8 | h[15]);
    f.ack = static_cast<uint16_t>(h[16] << 8 | h[17]);
    f.sinr = h[18];
    f.src_ssid = SsidCode(h[19]);
    f.crc_ok = true;
    return f;
}

void seal(Case& c) {   // CRC-16 over bytes 0 .. 19 (broken on purpose when header_crc_broken)
    const uint16_t crc = crc16_ccitt(Span<const uint8_t>(c.header, HEADER_CRC_BYTES));
    c.header[20] = static_cast<uint8_t>(crc >> 8);
    c.header[21] = static_cast<uint8_t>((crc & 0xFF) ^ (c.header_crc_broken ? 0x5A : 0));
}

// random header fields; the caller sets what the case is about, then render_from_fields() and seal()
void random_header(Case& c, uint32_t& rng) {
    for (int32_t i = 0; i < HEADER_CRC_BYTES; i++)
        c.header[i] = static_cast<uint8_t>(xorshift(rng));
    c.header[0] = static_cast<uint8_t>((below(rng, 16) << 4) | VERSION);   // any type, version 1
}

void set_payload_fields(Case& c, int32_t mode, int32_t rate, int32_t length, uint32_t& rng) {
    mode_byte(c) = static_cast<uint8_t>((below(rng, 4) << 6) | ((rate & 3) << 4) | (mode & 15));   // bits 6, 7 are not read by header_unpack
    c.header[14] = static_cast<uint8_t>(length >> 8);
    c.header[15] = static_cast<uint8_t>(length & 0xFF);
}

// what the transmitter of the case renders after the header: the announced payload when it can be built, otherwise (mode above 10, rate 3, length above 8000)
// a renderable stand-in of the same order (the receiver stops before it reads it)
void render_from_fields(Case& c) {
    const Header f = fields_of(c.header);
    c.render_payload = f.mode != NO_PAYLOAD && f.length > 0;
    c.render_mode = f.mode < N_MODES ? f.mode : f.mode % N_MODES;
    c.render_rate = f.rate < PAYLOAD_SPS_COUNT ? f.rate : 0;
    c.render_length = f.length <= MAX_LENGTH ? f.length : 300;
}

// ---------------------------------------------------------------- the burst

struct Rendered {
    std::vector<Cf> y;
    int64_t n0 = 0;                // preamble symbol 0 (the cell a perfect search gives), stream index
    int64_t header_peak = 0, training_peak = 0, burst_end = 0;
    std::vector<int64_t> codeword_mid;   // stream index of the middle data symbol of each codeword
    std::vector<uint8_t> user;     // user bytes sent (the bodies of the codewords, before the scrambler)
    int32_t n_codewords = 0;
    int64_t segment_end = 0;       // hi of payload_stage for the nominal start (the refined start differs by a fraction of a sample)
    int64_t payload_samples = 0;   // hi - lo of payload_stage for this burst (to know whether the default instance takes it)
};

struct Tx {
    Tx(CodewordEncoder&& e, Scrambler&& s) : encoder(std::move(e)), scrambler(std::move(s)) {}
    CodewordEncoder encoder;
    Scrambler scrambler;
    std::vector<float> taps[3], taps_base, ramp;
};

Tx make_tx() {
    Tx tx(assert_ok("CodewordEncoder", CodewordEncoder::create(8 * MAX_CW_BYTES)), assert_ok("Scrambler", Scrambler::create()));
    for (int32_t r = 0; r < 3; r++) {
        tx.taps[r].assign(rrc_tap_count(PAYLOAD_SPS[r], RRC_SPAN), 0.0f);
        assert_no_error("payload taps", rrc_taps(RRC_ALPHA, PAYLOAD_SPS[r], RRC_SPAN, KAISER_BETA, Span<float>(tx.taps[r].data(), static_cast<ptrdiff_t>(tx.taps[r].size()))));
    }
    tx.taps_base = tx.taps[2];
    tx.ramp.assign(RRC_SPAN / 2 * BASE_SPS, 0.0f);
    return tx;
}

void render(Tx& tx, const Case& c, Rendered& out) {
    uint8_t info[HEADER_INFO_BITS];
    unpack_bits(Span<const uint8_t>(c.header, HEADER_BYTES), Span<uint8_t>(info, HEADER_INFO_BITS));
    uint8_t header_bits[HEADER_CODED_BITS];
    assert_no_error("header block", tx.encoder.encode_codeword(Span<const uint8_t>(info, HEADER_INFO_BITS), HEADER_MODE_ID, Span<uint8_t>(header_bits, HEADER_CODED_BITS)));
    std::vector<Cf> scratch(HEADER_SYMBOLS), base(BURST_BASE_SYMBOLS);
    assert_no_error("header segment", header_segment_symbols(Span<const uint8_t>(header_bits, HEADER_CODED_BITS), Span<Cf>(scratch.data(), HEADER_SYMBOLS),
                                                             Span<Cf>(base.data(), BURST_BASE_SYMBOLS)));
    const int32_t sps = PAYLOAD_SPS[c.render_rate];
    std::vector<Cf> payload;
    int32_t n_payload_segment = 0;
    out.user.clear();
    out.codeword_mid.clear();
    out.n_codewords = 0;
    const int32_t burst_at = PAD;
    if (c.render_payload) {
        const int32_t length = c.render_length, mode = c.render_mode;
        const PayloadLayout layout = assert_ok("layout", payload_layout(length, mode));
        std::vector<uint8_t> framed(length);
        uint32_t s = c.seed * 2654435761u + 12345u;
        ptrdiff_t at = 0;
        for (int32_t i = 0; i < layout.n_codewords; i++) {
            const int32_t body = layout.bytes[i] - CRC_BYTES;
            for (int32_t j = 0; j < layout.bytes[i]; j++)
                framed[at + j] = static_cast<uint8_t>(xorshift(s));
            if (body >= 0) {   // lengths 1 .. 3 (one codeword shorter than a CRC) carry random bytes only
                crc32_append(Span<uint8_t>(framed.data() + at, layout.bytes[i]));
                for (int32_t j = 0; j < body; j++)
                    out.user.push_back(framed[at + j]);
                if ((c.broken_cw >> i) & 1u)
                    framed[at + layout.bytes[i] - 1] ^= 0x01;   // CRC-32 wrong, the body as sent
            }
            at += layout.bytes[i];
        }
        tx.scrambler.scramble_bytes(fields_of(c.header).seq, Span<uint8_t>(framed.data(), length));
        std::vector<uint8_t> bits(layout.n_coded_bits), cw_info(8 * MAX_CW_BYTES);
        ptrdiff_t from = 0, to = 0;
        for (int32_t i = 0; i < layout.n_codewords; i++) {
            unpack_bits(Span<const uint8_t>(framed.data() + from, layout.bytes[i]), Span<uint8_t>(cw_info.data(), 8 * layout.bytes[i]));
            assert_no_error("codeword", tx.encoder.encode_codeword(Span<const uint8_t>(cw_info.data(), 8 * layout.bytes[i]), mode, Span<uint8_t>(bits.data() + to, layout.coded[i])));
            from += layout.bytes[i];
            to += layout.coded[i];
        }
        const int32_t block = pilot_block_length(layout.n_data, PILOT_SPACING);
        n_payload_segment = TRAIN_LEN + block;
        payload.assign(n_payload_segment, Cf());
        std::vector<Cf> data(layout.n_data > HEADER_SYMBOLS ? layout.n_data : HEADER_SYMBOLS);
        assert_no_error("payload segment", payload_segment_symbols(Span<const uint8_t>(bits.data(), static_cast<ptrdiff_t>(bits.size())), length, mode, sps,
                                                                   Span<Cf>(data.data(), static_cast<ptrdiff_t>(data.size())), Span<Cf>(payload.data(), n_payload_segment)));
        out.n_codewords = layout.n_codewords;
        // stream index of the middle data symbol of each codeword: data symbol d sits at block position d + (pilots before it)
        int32_t first = 0;
        for (int32_t i = 0; i < layout.n_codewords; i++) {
            const int32_t d = first + layout.symbols[i] / 2;
            int32_t pos = 0, seen = -1;
            while (true) {
                if (!is_pilot_position(pos, layout.n_data, PILOT_SPACING) && ++seen == d)
                    break;
                pos++;
            }
            out.codeword_mid.push_back(burst_at + burst_training_peak(RRC_SPAN) + static_cast<int64_t>(TRAIN_LEN + pos) * sps);
            first += layout.symbols[i];
        }
        out.payload_samples = static_cast<int64_t>(static_cast<double>(n_payload_segment * sps) * (1.0 + 1e-4)) + 2 * RX_PAD + 2;
        out.segment_end = burst_at + burst_training_peak(RRC_SPAN) + static_cast<int64_t>(static_cast<double>(n_payload_segment * sps) * (1.0 + 1e-4)) + RX_PAD;
    }
    const int32_t n = burst_sample_count(n_payload_segment, sps, RRC_SPAN);
    out.y.assign(static_cast<size_t>(PAD) + n + PAD, Cf());
    const std::vector<float>& tp = tx.taps[c.render_payload ? c.render_rate : 2];
    assert_no_error("render", render_burst(Span<const Cf>(base.data(), BURST_BASE_SYMBOLS), Span<const Cf>(payload.data(), n_payload_segment), sps,
                                           Span<const float>(tx.taps_base.data(), static_cast<ptrdiff_t>(tx.taps_base.size())),
                                           Span<const float>(tp.data(), static_cast<ptrdiff_t>(tp.size())), RRC_SPAN, burst_render_defaults(),
                                           Span<float>(tx.ramp.data(), static_cast<ptrdiff_t>(tx.ramp.size())), Span<Cf>(out.y.data() + burst_at, n)));
    out.n0 = burst_at + burst_preamble_peak(RRC_SPAN);
    out.header_peak = burst_at + burst_header_peak(RRC_SPAN);
    out.training_peak = burst_at + burst_training_peak(RRC_SPAN);
    out.burst_end = burst_at + n;
}

// the stream of the case and its candidate
void make_stream(Tx& tx, const Case& c, Rendered& r, SearchCandidate& cand) {
    uint32_t rng = c.seed ^ 0xA5A5A5A5u;
    memset(static_cast<void*>(&cand), 0, sizeof(cand));
    std::vector<Cf>& y = r.y;
    int64_t n0 = 0;
    if (c.stream == Stream::BURST) {
        render(tx, c, r);
        n0 = r.n0 + c.jitter;
        for (Cf& v : y)   // the noise floor
            v += Cf(NOISE * uniform(rng), NOISE * uniform(rng));
        int64_t cut = -1;
        switch (c.cut) {
        case Cut::NONE: break;
        case Cut::IN_PREAMBLE: cut = r.n0 + 20 * BASE_SPS; break;
        case Cut::IN_HEADER: cut = r.header_peak + 100 * BASE_SPS; break;
        case Cut::HEADER_END: cut = r.training_peak; break;
        case Cut::HEADER_TAIL: cut = r.training_peak + RRC_SPAN / 2 * BASE_SPS; break;
        case Cut::IN_CODEWORD: cut = r.codeword_mid.empty() ? r.training_peak : r.codeword_mid[c.cut_codeword % r.codeword_mid.size()]; break;
        case Cut::BURST_END: cut = r.burst_end; break;
        case Cut::ONE_SHORT: cut = r.burst_end - 1; break;
        case Cut::SEGMENT_END: cut = (r.segment_end > 0 ? r.segment_end : r.burst_end + RX_PAD) + c.cut_offset; break;
        case Cut::COUNT: break;
        }
        if (cut > static_cast<int64_t>(y.size()))
            cut = static_cast<int64_t>(y.size());
        if (cut >= 0) {
            if (c.cut_zero_fill) {
                for (size_t i = static_cast<size_t>(cut); i < y.size(); i++)
                    y[i] = Cf(0.0f, 0.0f);
            } else {
                y.resize(static_cast<size_t>(cut));
            }
        }
    } else {
        y.assign(c.tiny ? 1 + below(rng, 4000) : 20000 + below(rng, 60000), Cf());
        n0 = 4 * below(rng, static_cast<int32_t>(y.size() / 4));
    }
    if (c.stream == Stream::NOISE_ONLY) {
        for (Cf& v : y)
            v = Cf(0.3f * uniform(rng), 0.3f * uniform(rng));
    }
    if (c.stream == Stream::DC_ONLY) {
        const Cf dc(uniform(rng), uniform(rng));
        for (Cf& v : y)
            v = dc;
    }
    if (c.stream == Stream::SQUARE) {
        const int32_t period = 2 + below(rng, 64);
        for (size_t i = 0; i < y.size(); i++)
            y[i] = (i / period) % 2 == 0 ? Cf(1.0f, 1.0f) : Cf(-1.0f, -1.0f);
    }
    const int64_t size = static_cast<int64_t>(y.size());
    if (c.mix != Mix::NONE && size > 0) {
        const int64_t len = 256 + below(rng, 20000);
        const int64_t from = below(rng, static_cast<int32_t>(size));
        const int64_t to = from + len < size ? from + len : size;
        float peak = 0.0f;
        for (const Cf& v : y)
            peak = std::fmax(peak, std::fmax(std::fabs(v.real()), std::fabs(v.imag())));
        const float clip = peak * (0.02f + 0.5f * std::fabs(uniform(rng)));
        const Cf dc(uniform(rng), uniform(rng));
        const float scale = (xorshift(rng) & 1u) != 0 ? 1e-4f : 1e3f;
        for (int64_t i = 0; i < size; i++) {
            Cf& v = y[static_cast<size_t>(i)];
            switch (c.mix) {
            case Mix::CLIPPED: v = Cf(std::fmax(-clip, std::fmin(clip, v.real())), std::fmax(-clip, std::fmin(clip, v.imag()))); break;
            case Mix::SILENT_BLOCK: if (i >= from && i < to) v = Cf(0.0f, 0.0f); break;
            case Mix::DC_BLOCK: if (i >= from && i < to) v = dc; break;
            case Mix::NOISE_BLOCK: if (i >= from && i < to) v = Cf(uniform(rng), uniform(rng)); break;
            case Mix::SCALED: v *= scale; break;
            default: break;
            }
        }
    }
    cand.edge = c.y0 + (n0 > 0 ? n0 - 64 : 0);
    cand.n_cells = 1 + c.extra_cells;
    cand.cells[0].n0 = c.y0 + n0;
    cand.cells[0].cfo_hz = 0.0;
    cand.cells[0].rho = 0.9;
    for (int32_t i = 1; i < cand.n_cells && i < SEARCH_MAX_CELLS; i++) {
        // other cells: near the first one, or anywhere in the stream (also at its two ends), any CFO the search allows
        const int32_t kind = below(rng, 3);
        int64_t p = kind == 0 ? n0 + 4 * (below(rng, 65) - 32) : (kind == 1 ? 4 * below(rng, static_cast<int32_t>(size / 4 + 1)) : (below(rng, 2) == 0 ? 0 : size - 1));
        cand.cells[i].n0 = c.y0 + p;
        cand.cells[i].cfo_hz = 6000.0 * uniform(rng);
        cand.cells[i].rho = 0.5;
    }
}

// ---------------------------------------------------------------- running and checking

struct Tally {
    int64_t cases = 0, failures = 0, decoded = 0, header_only = 0, header_failed = 0, other = 0;
    int64_t by_status[16] = {0};
    // task 0089 A.3: header rounds per cause, and the bursts whose rounds failed for both header causes (the case interpretation A3-a decides)
    int64_t rounds_eq_not_trainable = 0, rounds_positions_outside = 0, mixed_causes = 0;
};

bool valid_status(DemodStatus s) {
    switch (s) {
    case DemodStatus::NO_HEADER:
    case DemodStatus::HEADER_FAILED:
    case DemodStatus::HEADER_ONLY:
    case DemodStatus::PAYLOAD_TRUNCATED:
    case DemodStatus::PAYLOAD_TOO_LONG:
    case DemodStatus::PAYLOAD_BAD_FIELDS:
    case DemodStatus::PAYLOAD_DECODED:
    case DemodStatus::HEADER_EQ_NOT_TRAINABLE:
    case DemodStatus::HEADER_POSITIONS_OUTSIDE:
    case DemodStatus::PAYLOAD_EQ_NOT_TRAINABLE:
    case DemodStatus::PAYLOAD_CLOCK_NOT_ESTIMABLE:
    case DemodStatus::PAYLOAD_POSITIONS_OUTSIDE:
        return true;
    }
    return false;
}

void fail_case(Tally& t, const Case& c, const std::string& what) {
    t.failures++;
    if (t.failures <= MAX_REPORTED)
        expect_true(c.name + ": " + what, false);
}

void run_case(Demodulator& demod, Tx& tx, const Case& c, Tally& t) {
    if (test_option("trace").value_or("") == "1") {
        printf("    case %s\n", c.name.c_str());
        fflush(stdout);
    }
    t.cases++;
    Rendered probe;
    SearchCandidate cand;
    make_stream(tx, c, probe, cand);
    auto result = demod.demodulate(Span<const Cf>(probe.y.data(), static_cast<ptrdiff_t>(probe.y.size())), c.y0, cand);
    if (result.is_error()) {
        fail_case(t, c, std::string("demodulate() returned the error \"") + result.error().message().chars() + "\"");
        return;
    }
    const BurstResult r = result.value();
    if (test_option("trace").value_or("") == "1")
        printf("      -> %s\n", valid_status(r.status) ? status_name(r.status) : "?");
    if (!valid_status(r.status)) {
        fail_case(t, c, "status out of range");
        return;
    }
    t.by_status[static_cast<int32_t>(r.status)]++;
    t.rounds_eq_not_trainable += r.rounds_eq_not_trainable;
    t.rounds_positions_outside += r.rounds_positions_outside;
    if (r.rounds_eq_not_trainable > 0 && r.rounds_positions_outside > 0)
        t.mixed_causes++;
    if (c.stream != Stream::BURST || c.cut != Cut::NONE || c.mix != Mix::NONE || c.jitter != 0)
        return;   // damaged or no burst: any status
    // intact burst: what the receiver must give
    const Header f = fields_of(c.header);
    if (c.header_crc_broken || f.version != VERSION) {
        if (r.status != DemodStatus::HEADER_FAILED)
            fail_case(t, c, std::string("expected HEADER_FAILED, actual ") + status_name(r.status));
        t.header_failed++;
        return;
    }
    const Header& h = r.header;
    const bool same = h.type == f.type && h.version == f.version && memcmp(h.source.bytes, f.source.bytes, CALLSIGN_FIELD_LEN) == 0 && h.dest == f.dest && h.seq == f.seq &&
                      h.mode == f.mode && h.rate == f.rate && h.length == f.length && h.ack == f.ack && h.sinr == f.sinr && h.src_ssid == f.src_ssid && h.crc_ok;
    if (!r.header_ok || !same) {
        fail_case(t, c, std::string("the header is not decoded as sent (status ") + status_name(r.status) + ")");
        return;
    }
    if (!std::isfinite(r.sinr_hdr_db))
        fail_case(t, c, "header SINR not finite");
    if (!header_has_payload(f)) {
        if (r.status != DemodStatus::HEADER_ONLY)
            fail_case(t, c, std::string("expected HEADER_ONLY, actual ") + status_name(r.status));
        t.header_only++;
        return;
    }
    if (f.rate >= PAYLOAD_SPS_COUNT || f.length > MAX_LENGTH) {
        if (r.status != DemodStatus::PAYLOAD_BAD_FIELDS)
            fail_case(t, c, std::string("expected PAYLOAD_BAD_FIELDS, actual ") + status_name(r.status));
        t.other++;
        return;
    }
    if (probe.payload_samples > demod.max_payload_samples()) {
        if (r.status != DemodStatus::PAYLOAD_TOO_LONG)
            fail_case(t, c, std::string("expected PAYLOAD_TOO_LONG, actual ") + status_name(r.status));
        t.other++;
        return;
    }
    if (r.status != DemodStatus::PAYLOAD_DECODED) {
        fail_case(t, c, std::string("expected PAYLOAD_DECODED, actual ") + status_name(r.status));
        return;
    }
    bool cw_as_sent = r.n_codewords == probe.n_codewords;
    for (int32_t i = 0; cw_as_sent && i < r.n_codewords; i++)
        cw_as_sent = (r.cw_ok[i] != 0) == (((c.broken_cw >> i) & 1u) == 0);
    if (!cw_as_sent) {
        fail_case(t, c, "the codeword results are not those sent");
        return;
    }
    const Span<const uint8_t> user = demod.user();
    bool user_same = user.size() == static_cast<ptrdiff_t>(probe.user.size());
    for (ptrdiff_t i = 0; user_same && i < user.size(); i++)
        user_same = user[i] == probe.user[static_cast<size_t>(i)];
    if (!user_same)
        fail_case(t, c, "the user bytes are not those sent");
    if (r.payload_ok && !std::isfinite(r.sinr_pay_db))
        fail_case(t, c, "payload SINR not finite");
    t.decoded++;
}

// ---------------------------------------------------------------- the case sets

std::string hex(uint32_t v) {
    char b[16];
    snprintf(b, sizeof(b), "0x%02X", v);
    return b;
}

std::string describe(const Case& c) {
    const Header f = fields_of(c.header);
    std::string s = std::string(STREAM_NAMES[static_cast<int32_t>(c.stream)]) + " seed " + std::to_string(c.seed);
    if (c.stream != Stream::BURST)
        return s + (c.tiny ? " tiny" : "") + (c.y0 != 0 ? " y0 " + std::to_string(c.y0) : "") + " +" + std::to_string(c.extra_cells) + " cells";
    s += " type " + std::to_string(f.type) + " version " + std::to_string(f.version) + " mode byte " + hex(c.header[13]) + " length " + std::to_string(f.length) +
         " src_ssid " + hex(f.src_ssid.value()) + " call";
    for (int32_t i = 0; i < CALLSIGN_FIELD_LEN; i++)
        s += " " + hex(f.source.bytes[i]);
    if (c.header_crc_broken)
        s += " header CRC broken";
    if (c.broken_cw != 0)
        s += " broken codewords " + hex(c.broken_cw);
    if (c.cut != Cut::NONE)
        s += std::string(" cut ") + CUT_NAMES[static_cast<int32_t>(c.cut)] + (c.cut == Cut::IN_CODEWORD ? " " + std::to_string(c.cut_codeword) : "") +
             (c.cut == Cut::SEGMENT_END ? " " + std::to_string(c.cut_offset) : "") +
             (c.cut_zero_fill ? " (zeros after)" : " (stream ends)");
    if (c.mix != Mix::NONE)
        s += std::string(" + ") + MIX_NAMES[static_cast<int32_t>(c.mix)];
    if (c.y0 != 0)
        s += " y0 " + std::to_string(c.y0);
    if (c.jitter != 0)
        s += " jitter " + std::to_string(c.jitter);
    if (c.extra_cells != 0)
        s += " +" + std::to_string(c.extra_cells) + " cells";
    return s;
}

// a header with a payload of `length` bytes in `mode` at `rate`, the other fields random
Case payload_case(uint32_t seed, int32_t mode, int32_t rate, int32_t length) {
    Case c;
    c.seed = seed;
    uint32_t rng = seed;
    random_header(c, rng);
    set_payload_fields(c, mode, rate, length, rng);
    render_from_fields(c);
    return c;
}

void finish(Case& c) {
    seal(c);
    c.name = describe(c);
}

// The slow set: random cases over every field and every damage class (n of them, seeded), header lengths up to 8000 in any mode and rate.
std::vector<Case> random_cases(int32_t n, uint32_t seed) {
    std::vector<Case> v;
    uint32_t rng = seed;
    for (int32_t i = 0; i < n; i++) {
        const uint32_t cs = xorshift(rng);
        if (below(rng, 20) == 0) {   // no burst
            Case c;
            c.stream = static_cast<Stream>(1 + below(rng, 4));
            c.seed = cs;
            c.extra_cells = below(rng, 3);
            c.tiny = below(rng, 4) == 0;
            c.name = describe(c);
            v.push_back(c);
            continue;
        }
        const int32_t kind = below(rng, 4);
        const int32_t length = kind == 0 ? below(rng, 17) : (kind == 1 ? below(rng, 2001) : (kind == 2 ? below(rng, MAX_LENGTH + 1) : below(rng, 0x10000)));
        const int32_t mode = below(rng, 8) == 0 ? below(rng, 16) : below(rng, N_MODES);
        const int32_t rate = below(rng, 8) == 0 ? 3 : below(rng, 3);
        Case c = payload_case(cs, mode, rate, length);
        c.header[0] = static_cast<uint8_t>((below(rng, 16) << 4) | (below(rng, 10) == 0 ? below(rng, 16) : VERSION));
        c.header_crc_broken = below(rng, 40) == 0;
        if (below(rng, 4) == 0)
            c.broken_cw = xorshift(rng) & 0xFFFFu;
        if (below(rng, 3) == 0) {
            c.cut = static_cast<Cut>(1 + below(rng, static_cast<int32_t>(Cut::COUNT) - 1));
            c.cut_codeword = below(rng, 16);
            c.cut_zero_fill = below(rng, 2) == 0;
            c.cut_offset = below(rng, 41) - 20;
        }
        if (below(rng, 4) == 0)
            c.mix = static_cast<Mix>(1 + below(rng, static_cast<int32_t>(Mix::COUNT) - 1));
        if (below(rng, 8) == 0)
            c.jitter = 4 * (below(rng, 33) - 16);
        c.extra_cells = below(rng, 3);
        if (below(rng, 10) == 0)
            c.y0 = static_cast<int64_t>(xorshift(rng)) * 4;
        finish(c);
        v.push_back(c);
    }
    return v;
}

// The default set: each field class once, the cut points and the mixtures on a few base bursts, the whole streams without a burst.
std::vector<Case> default_cases() {
    std::vector<Case> v;
    uint32_t rng = 86001u;
    // every callsign byte 0x00 .. 0xFF (at position b mod 8, the others random), header only or a short payload (mode 0 .. 10, rate 0 .. 2, length 5 .. 60)
    for (int32_t b = 0; b < 256; b++) {
        const bool with_payload = (b & 1) != 0;
        Case c = payload_case(1000u + b, with_payload ? below(rng, N_MODES) : NO_PAYLOAD, below(rng, 3), with_payload ? 5 + below(rng, 56) : 0);
        c.header[1 + (b % CALLSIGN_FIELD_LEN)] = static_cast<uint8_t>(b);
        finish(c);
        v.push_back(c);
    }
    // every mode 0 .. 15 at every rate 0 .. 3, byte 19 (src_ssid, task 0093) clear and 0xFF: air data, the demodulator decodes any value (the code
    // range is the link layer's check, header_ssid_status)
    for (int32_t mode = 0; mode < 16; mode++) {
        for (int32_t rate = 0; rate < 4; rate++) {
            Case c = payload_case(2000u + 4 * mode + rate, mode, rate, 5 + below(rng, 120));
            c.header[19] = (mode + rate) % 2 == 0 ? 0x00 : 0xFF;
            finish(c);
            v.push_back(c);
        }
    }
    // every version and type value (version != 1: HEADER_FAILED), a broken header CRC
    for (int32_t version = 0; version < 16; version++) {
        Case c = payload_case(3000u + version, below(rng, N_MODES), 0, 40);
        c.header[0] = static_cast<uint8_t>((version << 4) | version);
        finish(c);
        v.push_back(c);
    }
    {
        Case c = payload_case(3100u, 2, 0, 100);
        c.header_crc_broken = true;
        finish(c);
        v.push_back(c);
    }
    // length classes: 0 .. 16, around the codeword boundaries 500 / 1000 / 1500, the top of the field, values above 8000
    std::vector<int32_t> lengths;
    for (int32_t l = 0; l <= 16; l++)
        lengths.push_back(l);
    for (int32_t l : {495, 496, 497, 499, 500, 501, 502, 503, 504, 505, 996, 1000, 1001, 1004, 1500, 1501, 7999, 8000, 8001, 8002, 9000, 0x7FFF, 0x8000, 0xFFFE, 0xFFFF})
        lengths.push_back(l);
    for (int32_t i = 0; i < 12; i++)
        lengths.push_back(17 + below(rng, 2000));
    for (size_t i = 0; i < lengths.size(); i++) {
        const int32_t l = lengths[i];
        // long payloads in the densest modes at the fastest rate (keeps the default set short); the rest random
        const int32_t mode = l > 2000 ? 8 + below(rng, 3) : below(rng, N_MODES);
        Case c = payload_case(4000u + static_cast<uint32_t>(i), mode, l > 2000 ? 0 : below(rng, 3), l);
        finish(c);
        v.push_back(c);
    }
    // the largest block (mode 0, length 8000, rate 0: inside the 3 s of the default instance) and a burst longer than the instance (PAYLOAD_TOO_LONG)
    for (int32_t rate : {0, 2}) {
        Case c = payload_case(4500u + rate, 0, rate, rate == 0 ? MAX_LENGTH : 3000);
        finish(c);
        v.push_back(c);
    }
    // CRC-32 of codewords wrong: one, several, all
    for (uint32_t broken : {0x1u, 0x2u, 0x5u, 0x7u}) {
        Case c = payload_case(5000u + broken, below(rng, N_MODES), below(rng, 3), 1100 + below(rng, 300));
        c.broken_cw = broken;
        finish(c);
        v.push_back(c);
    }
    // cut points: header only and three payload bursts, every cut class, stream ending there or zeros from there on
    const Case bases[4] = {payload_case(6000u, NO_PAYLOAD, 0, 0), payload_case(6001u, 0, 0, 1100), payload_case(6002u, 6, 1, 700), payload_case(6003u, 9, 2, 520)};
    for (int32_t b = 0; b < 4; b++) {
        for (int32_t k = 1; k < static_cast<int32_t>(Cut::COUNT); k++) {
            const int32_t n_cw = bases[b].render_payload ? codeword_count(bases[b].render_length) : 1;
            for (int32_t cw = 0; cw < (static_cast<Cut>(k) == Cut::IN_CODEWORD ? n_cw : 1); cw++) {
                for (int32_t zero = 0; zero < 2; zero++) {
                    Case c = bases[b];
                    c.cut = static_cast<Cut>(k);
                    c.cut_codeword = cw;
                    c.cut_zero_fill = zero != 0;
                    finish(c);
                    v.push_back(c);
                }
            }
        }
    }
    // the stream ends around the end of payload_stage's segment (the truncation guard and the regressor positions at their edge)
    for (int32_t b = 1; b < 4; b++) {
        for (int32_t off = -12; off <= 12; off++) {
            Case c = bases[b];
            c.cut = Cut::SEGMENT_END;
            c.cut_offset = off;
            finish(c);
            v.push_back(c);
        }
    }
    // mixtures on the base bursts, other cells, an absolute offset, a displaced first cell
    for (int32_t b = 0; b < 4; b++) {
        for (int32_t m = 1; m < static_cast<int32_t>(Mix::COUNT); m++) {
            for (int32_t rep = 0; rep < 2; rep++) {
                Case c = bases[b];
                c.seed = bases[b].seed + 100u * m + rep;   // another block / clip level; the burst bits stay (the seed of the payload bytes changes too: fine, damaged anyway)
                c.mix = static_cast<Mix>(m);
                c.extra_cells = rep * 2;
                finish(c);
                v.push_back(c);
            }
        }
        Case shifted = bases[b];
        shifted.y0 = 4000000000LL + 4 * b;
        finish(shifted);
        v.push_back(shifted);
        for (int32_t j : {-64, -8, 8, 64}) {
            Case c = bases[b];
            c.jitter = j;
            c.extra_cells = 2;
            finish(c);
            v.push_back(c);
        }
    }
    // streams without a burst: noise, silence, DC, a clipped square wave, with one to three cells (also at the stream's ends)
    for (int32_t s = 1; s <= 4; s++) {
        for (int32_t rep = 0; rep < 6; rep++) {
            Case c;
            c.stream = static_cast<Stream>(s);
            c.seed = 7000u + 10u * s + rep;
            c.extra_cells = rep % 3;
            c.tiny = rep >= 4;
            c.y0 = rep == 5 ? 977LL : 0;
            c.name = describe(c);
            v.push_back(c);
        }
    }
    // and 300 seeded random cases of the kind of the slow set
    const std::vector<Case> more = random_cases(300, 86006u);
    v.insert(v.end(), more.begin(), more.end());
    return v;
}

void run_set(const std::vector<Case>& cases, const char* label) {
    Demodulator demod = assert_ok("Demodulator", Demodulator::create());
    Tx tx = make_tx();
    Tally t;
    for (const Case& c : cases)
        run_case(demod, tx, c, t);
    printf("    %s: %lld cases, %lld failures; intact bursts checked: %lld payloads decoded as sent, %lld header only, %lld header failed, %lld other statuses as expected\n",
           label, static_cast<long long>(t.cases), static_cast<long long>(t.failures), static_cast<long long>(t.decoded), static_cast<long long>(t.header_only),
           static_cast<long long>(t.header_failed), static_cast<long long>(t.other));
    printf("    statuses:");
    for (int32_t s = 0; s <= static_cast<int32_t>(DemodStatus::PAYLOAD_POSITIONS_OUTSIDE); s++)
        printf(" %s %lld", status_name(static_cast<DemodStatus>(s)), static_cast<long long>(t.by_status[s]));
    printf("\n    header rounds not trainable %lld, header rounds with positions outside %lld, bursts with both causes %lld\n",
           static_cast<long long>(t.rounds_eq_not_trainable), static_cast<long long>(t.rounds_positions_outside), static_cast<long long>(t.mixed_causes));
    expect_equals("cases with an error or a result other than the specification's", 0LL, static_cast<long long>(t.failures));
}

}  // namespace

static TestSuite header_sweep_suite("HeaderSweep", [](Tester& it) {
    it("bursts with CRC-valid hostile headers, broken codewords, cuts at every class of point, clipped / silent / DC / noise blocks and streams without a burst give a status, never an abort or an error", [] {
        run_set(default_cases(), "default set");
    });
    it("a larger seeded random set of hostile bursts gives a status for every case, never an abort or an error", [] {
        const std::string n = test_option("cases").value_or("");
        run_set(random_cases(n.empty() ? 3000 : std::stoi(n), 86074u), "random set");
    }).tag("slow");
});
