// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The stages between the coded bits and the samples of a burst (sounder/frame_v1.py build_burst after encode_payload / encode_block):
//   1. bits -> symbols:  header_segment_symbols, payload_segment_symbols   (QAM map per codeword, pilots, Frank sequences, amplitude)
//   2. symbols -> samples: render_burst                                    (RRC shaping of both segments, ramps, optional RMS scaling)
// BurstBuilder (burst.h) composes them with the integer chain of frame/tx_frame.h. Free functions on plain data, no state: the
// caller owns every buffer (rules 1 and 2 of the streaming-ready design).
// Float type: float32 throughout (symbols, taps, samples); constants are computed in double and rounded once.
#ifndef MODEM_TX_BURST_STAGES_H
#define MODEM_TX_BURST_STAGES_H

#include <complex>
#include <cstdint>

#include "base/span.h"
#include "forward.h"
#include "modem_constants.h"
#include "tx/pulse.h"

namespace modem {

// Symbols of the first segment at BASE_SPS: Frank preamble (PREAMBLE_LEN) followed by the header block with pilots
// (HEADER_SYMBOLS_WITH_PILOTS, QPSK, pilot spacing PILOT_SPACING), all times segment_amplitude(BASE_SPS).
static constexpr int32_t BURST_BASE_SYMBOLS = PREAMBLE_LEN + HEADER_SYMBOLS_WITH_PILOTS;

// build_burst: hdr_syms = insert_pilots(encode_block(...)) and base = a_h x [PREAMBLE, hdr_syms]. header_bits = the HEADER_SYMBOLS x 2
// interleaved bits of frame/header_block.h; data_scratch.size() must be HEADER_SYMBOLS (the mapped symbols before the pilots);
// out.size() must be BURST_BASE_SYMBOLS.
ErrorOr<void> header_segment_symbols(Span<const uint8_t> header_bits, Span<std::complex<float>> data_scratch, Span<std::complex<float>> out);

// Data symbols of a payload block of `length` bytes on the air in ladder mode `mode` (payload_layout(length, mode).n_data).
ErrorOr<int32_t> payload_data_symbols(int32_t length, int32_t mode);

// Symbols of the second segment at `sps` samples per symbol: a_p x [TRAINING (Frank 6 x 6), data symbols with pilots], a_p =
// segment_amplitude(sps). payload_bits = the concatenated interleaved bits of the codewords as TxFrameEncoder::encode_payload writes
// them; every codeword is mapped on its own (the last symbol of a codeword is padded with zero bits, as encode_payload does).
// data_scratch.size() must be at least payload_data_symbols(); out.size() must be TRAIN_LEN + pilot_block_length(n_data, PILOT_SPACING).
// Errors: bad mode / length, sps < 1. payload_bits.size() not the sum of the codeword coded bits, or wrong sizes, abort (programming errors).
ErrorOr<void> payload_segment_symbols(Span<const uint8_t> payload_bits, int32_t length, int32_t mode, int32_t sps,
                                      Span<std::complex<float>> data_scratch, Span<std::complex<float>> out);

// What render_burst needs besides the symbols.
struct BurstRender {
    int32_t ramp_symbols;    // burst ramp over the outer ramp_symbols symbols of both tails (frame_v1 default 4; 1 .. RRC_SPAN / 2)
    RampShape ramp_shape;    // default RAISED_COSINE
    double rms_dbfs;         // scale the whole burst to this RMS (dB re full scale); NaN = natural scale (equal mean power per segment)
};
BurstRender burst_render_defaults();   // SHAPING_RAMP_SYMBOLS, RAISED_COSINE, NaN

// Samples of a burst: the base segment (BURST_BASE_SYMBOLS at BASE_SPS) plus, when n_payload_symbols > 0, the payload segment of
// n_payload_symbols symbols (training included) at sps_payload (the segments overlap by their filter tails, as in build_burst). span = RRC span in symbols (RRC_SPAN).
// Equals len(x) of build_burst. sps_payload is ignored without a payload.
int32_t burst_sample_count(int32_t n_payload_symbols, int32_t sps_payload, int32_t span);
// Index of the first preamble symbol peak, of the first header symbol, of the first training symbol and of the first payload symbol
// (info["preamble_peak"] ...): d = span x BASE_SPS / 2; the preamble peaks at d, the header at d + PREAMBLE_LEN x BASE_SPS, the training at
// header + HEADER_SYMBOLS_WITH_PILOTS x BASE_SPS, the payload TRAIN_LEN x sps_payload after the training.
int32_t burst_preamble_peak(int32_t span);
int32_t burst_header_peak(int32_t span);
int32_t burst_training_peak(int32_t span);

// Block-wise rendering (task 0073 item 3b: TX start = first block). The state is plain data: views of the symbols and taps (they must stay alive and
// unchanged until the last block), the ramp scratch and the position of the next sample. render_start checks everything once, render_block writes the
// next samples (any block size, also 1) and moves the position on; every sample is computed from the symbols alone (shape_add_range), so the blocks
// joined are bit-identical to the whole burst (render_burst is the loop over render_block, test: burst_stages.test.cpp). Per-block cost is the shaping
// of its own samples only; the ramp windows are computed on the first block that touches them (head, tail) and kept in the scratch.
struct BurstRenderState {
    enum Ramp : int32_t { RAMP_NONE = 0, RAMP_HEAD, RAMP_TAIL };
    Span<const std::complex<float>> base;
    Span<const std::complex<float>> payload;       // empty = none
    Span<const float> taps_base;
    Span<const float> taps_payload;
    int32_t sps_payload;                           // BASE_SPS without payload
    int32_t n_samples;                             // burst_sample_count
    int32_t next;                                  // the next sample to be written, 0 .. n_samples
    int32_t base_end;                              // samples of the base segment with its filter tail
    int32_t payload_start;                         // first sample of the payload segment
    int32_t ramp_head;                             // ramp lengths in samples
    int32_t ramp_tail;
    RampShape ramp_shape;
    Span<float> ramp_scratch;                      // at least max(ramp_head, ramp_tail); holds the window last used
    int32_t ramp_loaded;                           // Ramp: which window the scratch holds
};

// The arguments of render_burst without `out`. render.rms_dbfs must be NaN (the energy of the whole burst is not known before the last block: error);
// the burst then has the natural scale (equal mean power per segment). Errors: those of render_burst, except the output size.
ErrorOr<BurstRenderState> render_start(Span<const std::complex<float>> base, Span<const std::complex<float>> payload, int32_t sps_payload,
                                       Span<const float> taps_base, Span<const float> taps_payload, int32_t span, const BurstRender& render,
                                       Span<float> ramp_scratch);
// Writes the next min(out.size(), remaining) samples of the burst to out[0 ..) and returns how many (0 when the burst is finished).
ErrorOr<int32_t> render_block(BurstRenderState& state, Span<std::complex<float>> out);
// Samples not yet written.
int32_t render_remaining(const BurstRenderState& state);

// The optional RMS scaling of build_burst: all samples times 10^(rms_dbfs / 20) / (their RMS); nothing for a NaN or infinite rms_dbfs.
void apply_rms_scaling(Span<std::complex<float>> samples, double rms_dbfs);

// frame_v1.py build_burst from the symbols to the samples: out is cleared, base is shaped with taps_base (sps BASE_SPS), payload (empty
// = none) with taps_payload (sps_payload) starting span x sps_payload / 2 samples before the training peak, both added; the first
// ramp_symbols x BASE_SPS samples get the rising ramp, the last ramp_symbols x (sps of the last segment) the falling one; then the
// optional RMS scaling. ramp_scratch.size() must be at least ramp_symbols x max(BASE_SPS, sps_payload).
// = render_start, render_block until finished, then the RMS scaling (the only step that needs the whole burst).
// Errors: sps_payload < 1, ramp_symbols outside 1 .. span / 2 (frame_v1.py "extend" mode would insert extra symbols above span / 2: not ported). Wrong sizes (base, taps, ramp_scratch, out) abort (programming errors).
ErrorOr<void> render_burst(Span<const std::complex<float>> base, Span<const std::complex<float>> payload, int32_t sps_payload,
                           Span<const float> taps_base, Span<const float> taps_payload, int32_t span, const BurstRender& render,
                           Span<float> ramp_scratch, Span<std::complex<float>> out);

}  // namespace modem

#endif
