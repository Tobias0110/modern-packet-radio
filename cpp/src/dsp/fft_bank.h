// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// FftBank (task 0076 item 2): the power-of-two FFT sizes ABOVE what dsp/fft.h holds (8192 .. 131072 points: the ramp search of the pilot tracker, whose size is
// 2^ceil(log2(8 x pilots)) and reaches 131072 for the 9085 pilots of the longest burst at spacing 8), as one object with ONE shared work array.
//
// Why not one Fft per size: an Fft owns a work array and a staging array of 2 N floats each plus the scalar tables; for the five sizes that would be 3 x 2 MB per
// tracker where the bank needs 1 MB of work (the largest size; the transforms of one bank never run at the same time) and the PFFFT setups (8 N bytes per size, read-only).
// Everything is allocated in create(); the transforms allocate nothing. ONE FftBank MUST NOT RUN TWO TRANSFORMS AT THE SAME TIME (shared work array): one per thread, as Fft.
//
// The kernel is chosen PER SIZE by a mask given to create() (bit k = size 2^k): PFFFT (dsp/fft_kernel.h) or the scalar radix-2 reference kernel. The mask is the switch for
// the board result: a size where the scalar kernel wins on the A7 is changed by one constant (TRACK_RAMP_FFT_PFFFT_MASK in rx/tracking.h), nothing else. PFFFT entries need
// 16-byte aligned arrays (the staging copy of Fft is left out to save memory; any Buffer<T> is 64-byte aligned); a misaligned array is a programming error (aborts).
// Scaling = np.fft.fft (forward, unscaled); there is no inverse (the ramp search needs none).
#ifndef MODEM_DSP_FFT_BANK_H
#define MODEM_DSP_FFT_BANK_H

#include <complex>
#include <cstdint>

#include "base/buffer.h"
#include "dsp/fft_kernel.h"
#include "forward.h"

namespace modem {

class FftBank {
public:
    static constexpr int32_t MIN_LOG2 = 13;   // the sizes of dsp/fft.h end at 4096
    static constexpr int32_t MAX_LOG2 = 17;   // FFT_LARGE_MAX_SIZE
    static constexpr uint32_t ALL_PFFFT = 0xFFFFFFFFu;

    // Sizes 2^MIN_LOG2 .. largest power of two >= n_max (n_max <= 2^MAX_LOG2; n_max below 2^MIN_LOG2 gives an empty bank). pffft_mask: bit k set = PFFFT for the size
    // 2^k, clear = scalar radix-2 kernel. Errors: n_max above 2^MAX_LOG2, out of memory, PFFFT refusing a size.
    static ErrorOr<FftBank> create(int32_t n_max, uint32_t pffft_mask);
    FftBank(FftBank&& other);
    ~FftBank();
    FftBank(const FftBank&) = delete;
    FftBank& operator=(const FftBank&) = delete;
    FftBank& operator=(FftBank&&) = delete;

    bool has_size(int32_t n) const;
    bool uses_pffft(int32_t n) const;   // false for the scalar kernel and for a size the bank does not hold
    // np.fft.fft in place of data[0 .. n): n must be a size of the bank (programming error otherwise). data 16-byte aligned for a PFFFT size.
    void forward(int32_t n, Span<std::complex<float>> data) const;

    // Bytes owned: setups (PFFFT), shared work array, scalar tables (also the PFFFT setup memory that PFFFT allocates itself, 8 N bytes per size).
    ptrdiff_t memory_bytes() const { return m_bytes; }
    ptrdiff_t work_bytes() const { return m_work.size() * static_cast<ptrdiff_t>(sizeof(float)); }   // the shared work array alone
    // Bytes the bank for sizes up to n_max would own with the given mask (for the arena accounting of the demodulator and the bench; no allocation).
    static ptrdiff_t memory_bytes_for(int32_t n_max, uint32_t pffft_mask);

private:
    FftBank(Buffer<float>&& work, Buffer<std::complex<float>>&& twiddle, Buffer<int32_t>&& reverse, ptrdiff_t bytes);
    void set_views();

    Buffer<float> m_work;                          // 2 N_max floats, shared
    Buffer<std::complex<float>> m_twiddle;         // scalar sizes, one after the other
    Buffer<int32_t> m_reverse;
    FftTables m_tables[MAX_LOG2 + 1];              // index = log2 n; n = 0 for a size the bank does not hold
    ptrdiff_t m_bytes;
};

}  // namespace modem

#endif
