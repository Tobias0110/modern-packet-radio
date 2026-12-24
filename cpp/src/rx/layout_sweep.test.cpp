// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Layout identity sweep (task 0086 item B1): the audit of task 0085 (review-package-0085.md 2.2, reading B1) turned the receive-path size checks
// of rows 26, 28-30, 35, 38, 40, 42, 52, 55, 61-65 into `fatal` because both sides come from the same formula on the same received (length, mode).
// This suite makes that reading a test: for every mode 0..10 and every payload length the header can announce up to 8000 it cuts the buffers exactly
// as Demodulator::demodulate cuts them (payload_stage: tracker and track_normalise on the block; demodulate: pay_zt / pay_nv / user / cw_ok slices;
// sinr_payload: the codeword encoder, qam_map and insert_pilots on the decoded bits) out of buffers of the Demodulator's own region sizes, and runs the
// real PayloadDecoder::decode_payload and the real re-encode path on noise or silent symbols. The check is that no size or order check fires (`fatal` is
// active in every build: an abort ends the program) and that no call returns an Error; the data need not decode. The refusals (length above 8000,
// mode above 10) must be errors of payload_layout, never an abort. Untagged: the codeword boundaries +-8, 8000 and 200 seeded lengths; `slow`: every length.
#include <cmath>
#include <cstdio>
#include <string>
#include <vector>

#include "base/buffer.h"
#include "fec/codeword_encoder.h"
#include "frame/payload.h"
#include "modem_constants.h"
#include "rx/demodulator.h"
#include "rx/payload_decode.h"
#include "rx/tracking.h"
#include "test_framework.h"
#include "tx/mapper.h"
#include "tx/pilots.h"

using namespace modem;
using namespace test_framework;

namespace {

typedef std::complex<float> Cf;

static constexpr int32_t MAX_LENGTH = 8000;          // payload_length(MAX_USER_BYTES): the longest length payload_layout accepts
static constexpr int32_t MAX_REPORTED = 20;          // failures reported one by one; the rest are counted

uint32_t xorshift(uint32_t& s) {
    s ^= s << 13;
    s ^= s >> 17;
    s ^= s << 5;
    return s;
}

// uniform in (-1, 1)
float uniform(uint32_t& s) { return static_cast<float>(static_cast<double>(static_cast<int32_t>(xorshift(s))) / 2147483648.0); }

// The Demodulator's region sizes for its default instance (demodulator.cpp frame_bounds() and create(): the block and pilot bounds of payload length 8000
// over all modes, capped by DEMOD_DEFAULT_PAYLOAD_SAMPLES) and the buffers cut like carve() does.
struct Regions {
    int32_t max_block = 0;
    int32_t max_pilots = 0;
    std::vector<Cf> pay_z, pay_gain, pay_zt, zpil, ref, known, known_data;
    std::vector<float> pay_nv;
    std::vector<int32_t> pil;
    std::vector<uint8_t> user, coded;
};

void make_regions(Regions& r) {
    int32_t frame_block = 0, frame_pilots = 0;
    for (int32_t mode = 0; mode < N_MODES; mode++) {
        const PayloadLayout lay = assert_ok("payload_layout of length 8000", payload_layout(MAX_LENGTH, mode));
        const int32_t block = pilot_block_length(lay.n_data, PILOT_SPACING);
        if (block > frame_block)
            frame_block = block;
        if (block - lay.n_data > frame_pilots)
            frame_pilots = block - lay.n_data;
    }
    const int32_t cap_block = (DEMOD_DEFAULT_PAYLOAD_SAMPLES - 2 * RX_PAD) / PAYLOAD_SPS[0] + 1 - TRAIN_LEN;
    r.max_block = frame_block < cap_block ? frame_block : cap_block;
    const int32_t cap_pilots = r.max_block / (PILOT_SPACING - 1) + 3;
    r.max_pilots = frame_pilots < cap_pilots ? frame_pilots : cap_pilots;
    r.pay_z.assign(r.max_block, Cf());
    r.pay_gain.assign(r.max_block, Cf());
    r.pay_zt.assign(r.max_block, Cf());
    r.pay_nv.assign(r.max_block, 0.0f);
    r.zpil.assign(r.max_pilots, Cf());
    r.ref.assign(r.max_pilots, Cf());
    r.known.assign(r.max_block, Cf());
    r.known_data.assign(r.max_block, Cf());
    r.pil.assign(r.max_pilots, 0);
    r.user.assign(MAX_USER_BYTES, 0);
    r.coded.assign(2 * (8 * MAX_CW_BYTES + CONV_TAIL) + 16, 0);
}

template <typename T> Span<T> region(std::vector<T>& v, ptrdiff_t from, ptrdiff_t count) {
    // the carve bound of the arena region: a slice outside it is a finding of this sweep, reported before Span::slice (a MODULE_ASSERT) would abort
    if (from < 0 || count < 0 || from + count > static_cast<ptrdiff_t>(v.size()))
        throw std::string("slice [" + std::to_string(from) + ", +" + std::to_string(count) + ") outside a region of " + std::to_string(v.size()));
    return Span<T>(v.data(), static_cast<ptrdiff_t>(v.size())).slice(from, count);
}

struct Sweep {
    Sweep(PayloadDecoder&& d, PilotTracker&& t, CodewordEncoder&& e) : decoder(std::move(d)), tracker(std::move(t)), encoder(std::move(e)) {}
    PayloadDecoder decoder;
    PilotTracker tracker;
    CodewordEncoder encoder;
    Regions r;
    int64_t cases = 0;
    int64_t failures = 0;
    int64_t decoded_codewords = 0;
    int64_t erased_codewords = 0;
};

void report(Sweep& s, int32_t mode, int32_t length, const std::string& what) {
    s.failures++;
    if (s.failures <= MAX_REPORTED)
        expect_true("mode " + std::to_string(mode) + " length " + std::to_string(length) + ": " + what, false);
}

// One (length, mode) of the receive path, in the order of demodulate(): payload_stage's pilot positions, tracker and normalisation on the block,
// decode_payload with the slices of demodulate(), then sinr_payload's re-encoding of the decoded bits. `silent`: the tracked symbols are zeros
// with an infinite noise variance (every codeword erased); otherwise unit-power noise. rate: the payload rate index whose tracking half window is used.
void run_case(Sweep& s, int32_t length, int32_t mode, int32_t rate, bool silent, uint32_t seed) {
    s.cases++;
    auto layout_or = payload_layout(length, mode);
    if (layout_or.is_error()) {
        report(s, mode, length, std::string("payload_layout refused a length up to 8000: ") + layout_or.error().message().chars());
        return;
    }
    const PayloadLayout lay = layout_or.value();
    const int32_t n_data = lay.n_data;
    const int32_t block = pilot_block_length(n_data, PILOT_SPACING);
    Regions& r = s.r;
    try {
        // demodulate(): block > m_max_block is the status PAYLOAD_TOO_LONG before any slice; the default instance takes every frame length
        if (block > r.max_block) {
            report(s, mode, length, "block " + std::to_string(block) + " above the default instance's " + std::to_string(r.max_block));
            return;
        }
        // payload_stage: pilot positions; the room check before each write (require_pilot_room, here the throw below) and npil != block - n_data (require_pilot_count) are audit Q-c, `fatal` since task 0087 A.2 (a status in task 0086); the sweep mirrors both and requires that neither occurs
        int32_t npil = 0;
        for (int32_t i = 0; i < block; i++) {
            if (is_pilot_position(i, n_data, PILOT_SPACING)) {
                if (npil >= r.max_pilots)
                    throw std::string("more pilots than the region holds");
                r.pil[npil++] = i;
            }
        }
        if (npil != block - n_data || npil > r.max_pilots) {
            report(s, mode, length, "pilot count " + std::to_string(npil) + " (audit Q-c)");
            return;
        }
        const int32_t bps = MODE_BITS_PER_SYMBOL[mode];
        auto pv = pilot_values(bps, region(r.ref, 0, npil));
        if (pv.is_error()) {
            report(s, mode, length, std::string("pilot_values: ") + pv.error().message().chars());
            return;
        }
        // equalised block: noise, the pilots near their known values (the tracker needs a gain to track)
        uint32_t rng = seed;
        Span<Cf> z = region(r.pay_z, 0, block);
        for (int32_t i = 0; i < block; i++)
            z[i] = Cf(uniform(rng), uniform(rng));
        for (int32_t j = 0; j < npil; j++) {
            z[r.pil[j]] = r.ref[j] * Cf(1.0f + 0.1f * uniform(rng), 0.1f * uniform(rng));
            r.zpil[j] = z[r.pil[j]];
        }
        // rows 53 / 55 / 52: tracker advance, payload_track on the block, track_normalise
        s.tracker.reset();
        auto adv = s.tracker.advance(region(r.pil, 0, npil), region(r.zpil, 0, npil), region(r.ref, 0, npil));
        if (adv.is_error()) {
            report(s, mode, length, std::string("PilotTracker::advance: ") + adv.error().message().chars());
            return;
        }
        auto tr = s.tracker.payload_track(track_half_window(PAYLOAD_SPS[rate]), 0.05, block, region(r.pay_gain, 0, block));
        if (tr.is_error()) {
            report(s, mode, length, std::string("payload_track: ") + tr.error().message().chars());
            return;
        }
        track_normalise(region(r.pay_z, 0, block), region(r.pay_gain, 0, block), tr.value().nv, region(r.pay_zt, 0, block), region(r.pay_nv, 0, block));
        if (silent) {   // what track_normalise gives for a zero gain: no soft information (every codeword ERASED)
            for (int32_t i = 0; i < block; i++) {
                r.pay_zt[i] = Cf(0.0f, 0.0f);
                r.pay_nv[i] = HUGE_VALF;
            }
        }
        // demodulate(): user_length(kept.length) (header_has_payload guarantees length > CRC_BYTES there), then the payload decode (rows 26, 28-30, 35, 61-65)
        auto user_n = user_length(length);
        if (user_n.is_error()) {
            report(s, mode, length, std::string("user_length: ") + user_n.error().message().chars());
            return;
        }
        uint8_t cw_ok[MAX_CODEWORDS];
        auto decoded = s.decoder.decode_payload(region(r.pay_zt, 0, block), region(r.pay_nv, 0, block), length, mode, static_cast<uint16_t>(seed & 0xFFFF),
                                                PILOT_SPACING, region(r.user, 0, user_n.value()), Span<uint8_t>(cw_ok, lay.n_codewords));
        if (decoded.is_error()) {
            report(s, mode, length, std::string("decode_payload: ") + decoded.error().message().chars());
            return;
        }
        s.erased_codewords += decoded.value().n_erased;
        s.decoded_codewords += lay.n_codewords;
        const Span<const uint8_t> bits = s.decoder.info_bits();
        if (bits.size() != 8 * static_cast<ptrdiff_t>(length)) {
            report(s, mode, length, "info_bits() holds " + std::to_string(bits.size()) + " bits");
            return;
        }
        // sinr_payload (rows 38, 40, 42), run on every case (the receiver runs it when every CRC passed; the sizes are the same)
        int32_t bit_offset = 0, symbol_offset = 0;
        for (int32_t cw = 0; cw < lay.n_codewords; cw++) {
            const int32_t k = 8 * lay.bytes[cw];
            Span<uint8_t> coded = region(r.coded, 0, lay.coded[cw]);
            auto enc = s.encoder.encode_codeword(bits.slice(bit_offset, k), mode, coded);
            if (enc.is_error()) {
                report(s, mode, length, std::string("encode_codeword: ") + enc.error().message().chars());
                return;
            }
            auto mapped = qam_map(coded, bps, region(r.known_data, symbol_offset, lay.symbols[cw]));
            if (mapped.is_error()) {
                report(s, mode, length, std::string("qam_map: ") + mapped.error().message().chars());
                return;
            }
            bit_offset += k;
            symbol_offset += lay.symbols[cw];
        }
        auto inserted = insert_pilots(region(r.known_data, 0, n_data), bps, PILOT_SPACING, region(r.known, 0, block));
        if (inserted.is_error()) {
            report(s, mode, length, std::string("insert_pilots: ") + inserted.error().message().chars());
            return;
        }
    } catch (const std::string& what) {
        report(s, mode, length, what);
    }
}

// The refusals: payload_layout must return an error (never abort) for every length above 8000 the 16-bit field can carry in modes 0..15, and for every
// mode above 10 (4-bit field) at every length; header_has_payload is false for the modes 11..15 (the receiver never asks for their layout).
void check_refusals(int64_t& refused, int64_t& accepted_wrongly) {
    for (int32_t mode = 0; mode <= MODE_MASK; mode++) {
        for (int32_t length = 0; length <= 0xFFFF; length++) {
            const bool valid = mode < N_MODES && length <= MAX_LENGTH;
            if (valid)
                continue;
            auto layout = payload_layout(length, mode);
            if (layout.is_error())
                refused++;
            else
                accepted_wrongly++;
        }
    }
}

void run_lengths(const std::vector<int32_t>& lengths, const char* label) {
    Regions regions_probe;
    make_regions(regions_probe);
    Sweep s(assert_ok("PayloadDecoder", PayloadDecoder::create()), assert_ok("PilotTracker", PilotTracker::create(regions_probe.max_pilots)),
            assert_ok("CodewordEncoder", CodewordEncoder::create(8 * MAX_CW_BYTES)));
    make_regions(s.r);
    for (const int32_t length : lengths) {
        for (int32_t mode = 0; mode < N_MODES; mode++) {
            const uint32_t seed = 0x9E3779B9u ^ static_cast<uint32_t>(length * 16 + mode);
            run_case(s, length, mode, (length + mode) % static_cast<int32_t>(PAYLOAD_SPS_COUNT), (length + mode) % 5 == 0, seed | 1u);
        }
    }
    printf("    %s: %lld cases (%zu lengths x %d modes), %lld codewords decoded (%lld erased), %lld failures\n", label, static_cast<long long>(s.cases), lengths.size(), N_MODES,
           static_cast<long long>(s.decoded_codewords), static_cast<long long>(s.erased_codewords), static_cast<long long>(s.failures));
    expect_equals("cases of the sweep with an error or a slice outside its region", 0LL, static_cast<long long>(s.failures));
}

// lengths 5 .. 8000 are those the receiver decodes (header_has_payload: length > CRC_BYTES); 1 .. 4 have a layout but no user bytes
std::vector<int32_t> default_lengths() {
    std::vector<int32_t> v;
    std::vector<bool> taken(MAX_LENGTH + 1, false);
    auto add = [&](int32_t l) {
        if (l >= CRC_BYTES + 1 && l <= MAX_LENGTH && !taken[l]) {
            taken[l] = true;
            v.push_back(l);
        }
    };
    for (int32_t l = 1; l <= 8; l++)
        add(l);
    for (int32_t b = MAX_CW_BYTES; b <= MAX_LENGTH; b += MAX_CW_BYTES)
        for (int32_t d = -8; d <= 8; d++)
            add(b + d);
    uint32_t rng = 20261206u;
    int32_t extra = 0;
    while (extra < 200) {
        const int32_t l = 1 + static_cast<int32_t>(xorshift(rng) % MAX_LENGTH);
        if (l > CRC_BYTES && !taken[l]) {
            add(l);
            extra++;
        }
    }
    return v;
}

}  // namespace

static TestSuite layout_sweep_suite("LayoutSweep", [](Tester& it) {
    it("payload_layout refuses every length above 8000 and every mode above 10 the header fields can carry, with an error", [] {
        int64_t refused = 0, accepted = 0;
        check_refusals(refused, accepted);
        printf("    %lld refusals checked\n", static_cast<long long>(refused));
        expect_equals("(length, mode) pairs outside the frame that payload_layout accepted", 0LL, static_cast<long long>(accepted));
        expect_equals("refusals: 16 modes x 65536 lengths minus the 11 x 8001 valid pairs", 16LL * 65536 - 11LL * 8001, static_cast<long long>(refused));
    });
    it("the lengths 1 .. 4, which no receiver decodes (no user bytes), have a layout and decode_payload refuses 1 .. 3 with an error, never an abort", [] {
        PayloadDecoder decoder = assert_ok("PayloadDecoder", PayloadDecoder::create());
        for (int32_t length = 1; length <= CRC_BYTES; length++) {
            for (int32_t mode = 0; mode < N_MODES; mode++) {
                const PayloadLayout lay = assert_ok("payload_layout", payload_layout(length, mode));
                const int32_t block = pilot_block_length(lay.n_data, PILOT_SPACING);
                std::vector<Cf> zt(block, Cf(0.5f, -0.5f));
                std::vector<float> nv(block, 0.1f);
                uint8_t user[1] = {0};
                uint8_t cw_ok[MAX_CODEWORDS];
                auto d = decoder.decode_payload(Span<const Cf>(zt.data(), block), Span<const float>(nv.data(), block), length, mode, 1, PILOT_SPACING,
                                                Span<uint8_t>(user, 0), Span<uint8_t>(cw_ok, lay.n_codewords));
                if (length < CRC_BYTES)
                    expect_error("decode_payload of length " + std::to_string(length), ErrorCode::ARGUMENT_OUT_OF_RANGE, d);
                else
                    expect_no_error("decode_payload of length 4 (no user bytes)", d);
            }
        }
    });
    it("every codeword boundary +-8, the length 8000 and 200 seeded lengths in every mode: demodulate()'s slices and the real decode and re-encode run without an abort or an error", [] {
        run_lengths(default_lengths(), "default subset");
    });
    it("every payload length 5 .. 8000 in every mode: demodulate()'s slices and the real decode and re-encode run without an abort or an error", [] {
        std::vector<int32_t> all;
        for (int32_t l = CRC_BYTES + 1; l <= MAX_LENGTH; l++)
            all.push_back(l);
        run_lengths(all, "exhaustive");
    }).tag("slow");
});
