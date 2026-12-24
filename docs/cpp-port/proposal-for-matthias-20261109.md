# Proposal for Matthias: how to organise the SIMD kernels (task 0062 item 4d)

**Proposal only.** `porting-guide.md` and `cpp-style-guide.md` are Matthias's. Nothing here changes them; take what you like.
Evidence: `docs/cpp-port/board-spike-20261108.md` addendum 2, section B4 (board: NanoPi NEO Core H3 at 1296 MHz; PC: x86-64), spike sources in `cpp-spike/src/` (`kernels.h`, `vext_kernels.h`, `pipeline_proxy.h`).

## What the measurements say
| kernel | A7 scalar | A7 hand NEON | A7 GCC vector extensions | x86 scalar -O3 | x86 vector extensions SSE2 / AVX2 |
|---|---:|---:|---:|---:|---:|
| Viterbi K=7 int16 (M steps/s), saturating metrics | 0.60 | 2.41 | 1.31 | 7.53 | 17.3 / 21.2 |
| same, wrapping metrics (bit-exact for our int8 LLRs) | | | 2.29 | | 25.8 / 34.2 |
| complex FIR 15 taps (M outputs/s) | 3.96 (planar auto-vectorised 5.0-5.3) | - | 2.97 | 47.2 (planar 200) | 162 / 154 |
| real 125-tap FIR, 4:1 decimation (ms per s of input) | 51.6 | 26.0 | - | | |

1. Integer kernels made of operations every SIMD set has (add, compare, select, shuffle) port well with vector extensions. One source gave 95 % of hand NEON on the A7 and 3-4 x scalar on x86, with no `#ifdef`.
2. Where the fast path needs a special instruction (saturating add `vqadd`), the vector-extension form is about half as fast. Compare-and-select saturation is not recognised by GCC.
3. Float FIR kernels on the A7: vector extensions were slower than scalar. A planar (split re/im) layout with plain loops, auto-vectorised by GCC, was the best portable form, and hand NEON beat both for the decimating filter.
4. The NEON kernels' bit-exact tests run on the PC under qemu-user in the cross-build Docker image (a few seconds per kernel). So NEON code can be tested in the ordinary test suite without the board.
5. The project's load target does not need more SIMD than now: with the NEON Viterbi and the NEON fused filter, the worst conforming case uses 0.43 of one core (target 0.70).

## Proposal
- **The scalar kernel is the specification.** One plain C++ function per kernel, written for clarity, used on every target and as the reference in the tests. Integer kernels must match it bit for bit; float kernels must match within a stated relative error (here 1e-5 of the output RMS).
- **Optional fast variants, each in its own file, chosen by the build and not by `#ifdef`s inside functions:**
  - `kernel_vext.*` (GCC/Clang vector extensions) only for kernels where it measures within about 10 % of hand NEON on the A7 (today: none in production; the wrapping Viterbi would qualify if wrapping metrics with periodic normalisation are accepted);
  - `kernel_neon.*` (intrinsics) where a NEON-specific instruction matters (Viterbi with `vqadd`, the decimating FIR);
  - nothing for x86 unless a PC tool needs speed: the PC uses the scalar or vext file.
- **Build flag:** one CMake option per target (for example `MODEM_SIMD=neon|vext|none`) that selects the files. `none` must always build and pass, which keeps the scalar path alive.
- **Tests:**
  - every fast variant is tested against the scalar reference with random blocks and random lengths (the spike used 1000 blocks);
  - the ARM build's tests run under qemu-user in CI or `pytest`, and on the board only for timing;
  - a test fails if a variant's file exists but the build silently falls back to scalar (the spike found the PFFFT NEON define missing that way).
- **No third-party SIMD library.** The kernels involved are few (Viterbi ACS, two or three FIR forms, FFT via PFFFT), and the measurements above show that the right form differs per kernel anyway.

## Questions for Matthias
1. Do you accept GCC/Clang vector extensions in the code base at all (`__builtin_shuffle` is GCC-only; Clang spells it `__builtin_shufflevector`)?
2. Wrapping path metrics in the Viterbi (with normalisation) instead of saturating: acceptable if the bit-exact tests stay green? They make the portable form nearly as fast as hand NEON.
3. File layout and the option name: your call.
