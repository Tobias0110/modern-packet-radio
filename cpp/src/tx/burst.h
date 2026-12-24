// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// One burst of frame v1: header fields + user bytes -> complex baseband samples at FS (sounder/frame_v1.py build_burst).
// Composition only: frame/tx_frame.h (the integer chain up to the interleaved bits), then tx/burst_stages.h (bits -> symbols ->
// samples). One call builds one burst; the object owns scratch memory and the constant RRC taps, all allocated in create(), and keeps
// nothing from one call to the next (rules 1 and 2 of the streaming-ready design). The taps depend only on the Kaiser beta given to
// create(), like the Viterbi tables on the code; per-call options (ramp, RMS) are arguments.
// Float type: float32 samples and symbols (error bound and measured maximum: docs/cpp-port/review-package-0072.md modules 5d-5e).
#ifndef MODEM_TX_BURST_H
#define MODEM_TX_BURST_H

#include <complex>
#include <cstdint>

#include "base/buffer.h"
#include "forward.h"
#include "frame/header.h"
#include "frame/tx_frame.h"
#include "tx/burst_stages.h"

namespace modem {

// The "info" dict of build_burst (segment timing in samples, symbol counts); peaks are -1 for a segment that is not there.
struct BurstInfo {
    Header header;            // as sent (mode, rate, length set from the payload)
    int32_t preamble_peak;
    int32_t header_peak;
    int32_t training_peak;
    int32_t payload_peak;
    int32_t n_header;         // header symbols with pilots (HEADER_SYMBOLS_WITH_PILOTS)
    int32_t n_training;       // TRAIN_LEN, 0 without payload
    int32_t n_payload;        // payload symbols with pilots, without the training
    int32_t n_payload_data;   // payload data symbols without pilots
    int32_t n_codewords;
    int32_t sps_payload;      // BASE_SPS without payload
    int32_t length;           // samples
};

class BurstBuilder {
public:
    // Memory for payloads of up to max_user_bytes user bytes (1 .. MAX_USER_BYTES) in every mode and rate, and the RRC taps of
    // sps 8 / 16 / 32 (RRC_ALPHA, RRC_SPAN, Kaiser window beta, 0 = plain RRC; frame_v1 default KAISER_BETA).
    static ErrorOr<BurstBuilder> create(int32_t max_user_bytes, double kaiser_beta);
    BurstBuilder(BurstBuilder&& other);
    BurstBuilder(const BurstBuilder&) = delete;
    BurstBuilder& operator=(const BurstBuilder&) = delete;
    BurstBuilder& operator=(BurstBuilder&&) = delete;

    // Samples of the burst build_burst would return: without a payload (has_payload false; mode, rate, n_user ignored) the base segment,
    // else for n_user user bytes in ladder mode `mode` at payload rate index `rate` (0 / 1 / 2).
    // Errors: payload too long, mode or rate out of range, n_user below 1.
    ErrorOr<int32_t> burst_length(bool has_payload, int32_t mode, int32_t rate, int32_t n_user) const;
    // Largest burst_length of this builder (every mode, rate 2 = 7.08 ksym/s, max_user_bytes): size of a reusable output buffer.
    ErrorOr<int32_t> max_burst_length() const;

    // frame_v1.py build_burst(header, payload, mode, symbol_rate, rms_dbfs, ramp_symbols, shaping): Kaiser RRC (of create()), ramp
    // shape and length and the optional RMS scaling from `render`. header, has_payload, mode, rate (an index: rate_index(symbol_rate))
    // and user as TxFrameEncoder::encode_burst. out.size() must be burst_length(...). Errors: those of encode_burst and
    // render_burst, more user bytes than create() allowed. A wrong out size aborts (a programming error).
    ErrorOr<BurstInfo> build_burst(const Header& header, bool has_payload, int32_t mode, int32_t rate, Span<const uint8_t> user,
                                   const BurstRender& render, Span<std::complex<float>> out);

    // The same burst in two steps (task 0073 item 3b: TX start = first block). start_burst does everything that needs the whole payload at once
    // (the integer chain, the bits -> symbols stage, all of it in the scratch of this builder), keeps the render state with nothing shaped yet
    // inside the builder and returns the info as build_burst does. Then render_block(out) (any block size) shapes the next samples of that
    // burst; the blocks joined are bit-identical to build_burst's output (build_burst is exactly this loop). Lifetime: the render state views the
    // builder's own buffers and is never handed out; it lives from a successful start_burst until the next start_burst or build_burst call of
    // this builder, so there is one burst in flight per builder (a new start_burst or a build_burst ends the burst before it, also an unfinished one).
    // render.rms_dbfs must be NaN (error otherwise: the RMS scaling needs the whole burst; build_burst applies it after the last block).
    // Errors: those of build_burst, except the output size; after an error no burst is in flight.
    ErrorOr<BurstInfo> start_burst(const Header& header, bool has_payload, int32_t mode, int32_t rate, Span<const uint8_t> user, const BurstRender& render);
    // Writes the next min(out.size(), render_remaining()) samples of the burst in flight to out[0 ..) and returns how many (0 when the burst is
    // finished). Calling it with no burst in flight (before the first start_burst, or after a failed one) is a programming error (call order,
    // MODULE_ASSERT); where the check is compiled out it writes nothing and returns 0, because the idle state has no samples left.
    ErrorOr<int32_t> render_block(Span<std::complex<float>> out);
    // Samples of the burst in flight not yet written (0 with no burst in flight).
    int32_t render_remaining() const;

private:
    BurstBuilder(int32_t max_user_bytes, TxFrameEncoder&& frame, Buffer<uint8_t>&& header_bits, Buffer<uint8_t>&& payload_bits,
                 Buffer<std::complex<float>>&& data, Buffer<std::complex<float>>&& base, Buffer<std::complex<float>>&& payload,
                 Buffer<float>&& taps, Buffer<float>&& ramp);
    Span<const float> taps_of_rate(int32_t rate) const;   // the RRC taps of PAYLOAD_SPS[rate] (rate 2 = BASE_SPS)

    int32_t m_max_user_bytes;
    TxFrameEncoder m_frame;
    BurstRenderState m_render;                      // the burst in flight (views of the buffers below); all zero = none
    bool m_burst_started;
    Buffer<uint8_t> m_header_bits;                  // HEADER_CODED_BITS
    Buffer<uint8_t> m_payload_bits;                 // the largest payload block of max_user_bytes
    Buffer<std::complex<float>> m_data;             // data symbols of the payload (before the pilots); also the header's before BASE
    Buffer<std::complex<float>> m_base;             // BURST_BASE_SYMBOLS
    Buffer<std::complex<float>> m_payload;          // TRAIN_LEN + the largest pilot block
    Buffer<float> m_taps;                           // the taps of sps 8, 16, 32 one after the other (constant after create)
    Buffer<float> m_ramp;                           // RRC_SPAN / 2 x BASE_SPS ramp samples
};

}  // namespace modem

#endif
