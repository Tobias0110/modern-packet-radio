Written for: the project owner and Matthias (task 0079 item 2b).

# What GCC already vectorises in the receiver (AArch64 product flags, GCC 14.2)

## Summary

GCC reports about 95 loops over `double` / `std::complex<double>` data in the receiver sources (rx, dsp, fec; loops that only contain other loops are listed in the tables as "outer loop" and counted separately: 28). Types are read from the source line, not from GCC.

- Vectorised: 13 loops (all element-wise: zero fills, copies and narrowing conversions, position tables, one divide loop, plus one loop of three sums, see tracking.cpp:448).
- Reductions refused only because of floating-point order: 9 loops. Evidence: the same files compiled once more with `-fassociative-math -fno-signed-zeros -fno-trapping-math` (experiment only, not a product flag) vectorise exactly these loops and no others (list below). GCC itself prints only "unsupported use in stmt" or "relevant stmt not supported" for them; the text "unsafe fp math" does not appear in the logs.
- Other sum reductions not vectorised, for other reasons first (complex<double> data type, cos / sin in the body, not profitable): 16 loops. Associative flags do not change them.
- Not vectorised for other reasons: 57 loops (libm calls cos / sin / atan2 / hypot: no vector versions in the build; carried phasor recursions; control flow with early return; search loops with compare-and-select; complex<double> element-wise loops that GCC rejects as "unsupported data-type complex double").
- Element-wise loop that becomes vectorisable with `-fcx-limited-range` (a flag the build does not use; CLAUDE.md allows it; second experiment): rx/equalizer.cpp lines 24, 63 and 120 (`scaled_row`, the normal-matrix accumulation `A[j*p+k] += conj(fn[j])*fn[k]`, and the weight scaling). Nothing else changed. GCC does not print why. Probable reason (not confirmed by the log): without this flag complex multiplication and division carry the NaN/inf fallback call (`__muldc3`, `__divdc3`), which is control flow in the loop. Not tried: whether the vectorised result is bit-identical (this report only tells what GCC does).

### Clock-grid code (clock_grid.cpp and what `ClockGrid::cost()` calls), listed separately

`ClockGrid::cost()` calls `eq_regressors` (equalizer.cpp 160-161), `eq_press` -> `train_core` (equalizer.cpp 24-120) -> `cholesky_*` (small_linalg.cpp), and `PilotTracker::advance` / `track_at_pilots` (tracking.cpp 223, 272, 287, 315, 335-340, 59, 365, 439), and has its own loops (clock_grid.cpp 135, 179). `eq_train_select` is not called by the grid (only `eq_press`). Per grid point means once per `cost()` call.

Double loops in the clock-grid code (not counting outer loops): 31; 2 refused: FP order (verified), 23 not vectorised, other reason, 3 vectorised, 3 not vectorised; vectorises with -fcx-limited-range.

| loop | type | kind | GCC result |
|---|---|---|---|
| dsp/small_linalg.cpp:16 | double (norm of complex<double>) | reduction (sum) | refused: FP order (verified) |
| dsp/small_linalg.cpp:24 | complex<double> | reduction (sum) | not vectorised, other reason |
| dsp/small_linalg.cpp:37 | complex<double> | reduction (sum) | not vectorised, other reason |
| dsp/small_linalg.cpp:43 | complex<double> | reduction (sum) | not vectorised, other reason |
| dsp/small_linalg.cpp:53 | complex<double> | element-wise | not vectorised, other reason |
| dsp/small_linalg.cpp:56 | complex<double> | element-wise | not vectorised, other reason |
| rx/clock_grid.cpp:26 | double | search / min / max | not vectorised, other reason |
| rx/clock_grid.cpp:135 | double | element-wise | vectorised |
| rx/clock_grid.cpp:179 | complex<double> / complex<float> | element-wise | not vectorised, other reason |
| rx/clock_grid.cpp:204 | double | control flow / early exit | not vectorised, other reason |
| rx/equalizer.cpp:24 | complex<double> from complex<float> | element-wise | not vectorised; vectorises with -fcx-limited-range |
| rx/equalizer.cpp:39 | complex<double> | reduction (sum) | not vectorised, other reason |
| rx/equalizer.cpp:54 | complex<double> | element-wise | not vectorised, other reason |
| rx/equalizer.cpp:56 | complex<double> | element-wise | not vectorised, other reason |
| rx/equalizer.cpp:63 | complex<double> | element-wise | not vectorised; vectorises with -fcx-limited-range |
| rx/equalizer.cpp:73 | complex<double> | element-wise | not vectorised, other reason |
| rx/equalizer.cpp:80 | complex<double> | reduction (sum) | not vectorised, other reason |
| rx/equalizer.cpp:90 | complex<double> | element-wise | not vectorised, other reason |
| rx/equalizer.cpp:98 | complex<double> | reduction (sum) | not vectorised, other reason |
| rx/equalizer.cpp:108 | double | reduction (sum) | not vectorised, other reason |
| rx/equalizer.cpp:110 | double | reduction (sum) | refused: FP order (verified) |
| rx/equalizer.cpp:120 | complex<double> | element-wise | not vectorised; vectorises with -fcx-limited-range |
| rx/equalizer.cpp:161 | double | control flow / early exit | not vectorised, other reason |
| rx/tracking.cpp:59 | double | libm call (cos, sin, atan2, hypot) | not vectorised, other reason |
| rx/tracking.cpp:223 | complex<double> | element-wise | not vectorised, other reason |
| rx/tracking.cpp:272 | complex<double> -> complex<float> | element-wise | vectorised |
| rx/tracking.cpp:287 | double | search / min / max | not vectorised, other reason |
| rx/tracking.cpp:315 | complex<double> | libm call (cos, sin, atan2, hypot) | not vectorised, other reason |
| rx/tracking.cpp:340 | double / complex<double> | reduction (sum) | not vectorised, other reason |
| rx/tracking.cpp:365 | double | libm call (cos, sin, atan2, hypot) | not vectorised, other reason |
| rx/tracking.cpp:439 | complex<double> -> complex<float> | element-wise | vectorised |

Two of the nine FP-order refusals are in the grid code: equalizer.cpp:110 (`fro2 += norm(Ai[j,k])`, a sum over p x p entries) and small_linalg.cpp:16 (`d -= norm(a)`, a sum over j entries). The big per-grid-point cost, the normal-matrix accumulation (equalizer.cpp:63), is element-wise, not a reduction: its sum over the rows stays in order inside every matrix element, so vectorising over k keeps the results bit-identical in principle. GCC refuses it only for the complex<double> data type (see the experiment above).

Reductions refused for FP order, all files (verified by the associative-math experiment):

- dsp/small_linalg.cpp:16: d -= norm(a): sum
- rx/demodulator.cpp:55: sinr_of: num_re, num_im, den, es: four sums
- rx/demodulator.cpp:64: sinr_of: err sum
- rx/equalizer.cpp:110: fro2 += norm(Ai[j,k]): sum
- rx/idle_kernel_scalar.cpp:44: acc += re^2 + im^2: sum (scalar reference kernel)
- rx/matched_filter.cpp:58: re += ht*x_re, im += ht*x_im: sums over the taps (mf_direct)
- rx/refine.cpp:199: sw, sx, sy, sxx, sxy: five sums (weighted line fit)
- rx/search.cpp:138: sa += w*|a|^2, sb += w*|b|^2: two sums
- rx/tracking.cpp:516: ref_power += |ref|^2: sum

## Compiler command line

From `cpp/build.sh cross-a64 --simd neon` (`CXXFLAGS`, `cross-a64-inner`), image `raspi-spike-cross`, `aarch64-linux-gnu-g++` (Debian 14.2.0-19). Run in the container as in build.sh, one file at a time, `-c -o /dev/null`, two compiles in parallel:

```
docker run --rm -v "$REPO:/work" -v $SCRATCH/vec:/vec -w /work -u "$(id -u):$(id -g)" raspi-spike-cross bash /vec/run.sh
aarch64-linux-gnu-g++ -std=c++17 -Wall -Wextra -Wpedantic -Wshadow -fno-exceptions -fno-rtti \
   -Icpp/src -Icpp/generated -Icpp/tests -Icpp/third_party/pffft \
   -O3 -mcpu=cortex-a72 -ffp-contract=fast -DMODEM_SIMD_ID=2 -DMODEM_HAVE_VEXT -DMODEM_HAVE_NEON \
   -fopt-info-vec-all=/vec/<file>.all -c cpp/src/<dir>/<file>.cpp -o /dev/null
```
Differences from build.sh, none of which changes code generation: `-Werror` left out, because with it GCC stops on two separate `-fopt-info-vec-*` outputs ("ignoring possibly conflicting option"); `-fopt-info-vec-all` replaces `-fopt-info-vec-optimized` plus `-fopt-info-vec-missed` (one file with both kinds; the "notes" lines are ignored here). Sources: all 59 non-test `cpp/src/*/*.cpp` files that the NEON build compiles (`*_kernel_vext.cpp`, `*_select_none.cpp`, `*_select_vext.cpp` are not part of it). PFFFT (C, third party) was not compiled; the NEON FFT and the NEON kernels use intrinsics and are not auto-vectorised code. tx/ and frame/ were compiled but are not tabulated here.

Experiments (diagnostic only, not product flags): (1) the same plus `-fassociative-math -fno-signed-zeros -fno-trapping-math`; (2) the same as the product line plus `-fcx-limited-range`. A loop counts as "newly vectorised" when a `loop vectorized` message at its line appears only in the experiment. Loops inside inlined header code (std::complex, error_or.h) are not tabulated.

Vector widths are as GCC prints them ("using vectors of size N bytes"): 16 bytes = one NEON Q register (2 doubles or 4 floats), 8 bytes = one D register. Several widths for one line mean the loop and its epilogue (or several inlined copies) were vectorised with different widths. "vectorised: yes" means at least one instance of the loop (an inlined copy counts) was vectorised. A line can appear more than once in the GCC log when a function is inlined in several places; the table merges them.

How the loop kinds were decided: from reading the source line (element-wise = every output element depends only on its own inputs; reduction = a scalar accumulator `+=` over the loop; carried recurrence = the next iteration needs a value from the previous one that is not a plain sum, e.g. a phasor recursion). Reductions can only be vectorised by changing the summation order, which GCC does not do without `-fassociative-math` (part of `-ffast-math`, which the project forbids). Element-wise loops can be vectorised with bit-identical results.

## Tables

### dsp/fft.cpp

| loop (line) | function | type | vectorised | width | reason (GCC) | kind |
|---|---|---|---|---|---|---|
| fft.cpp:51 | Fft::create | double | no |  | relevant stmt not supported: _11 = cos (angle_75); | libm call (cos, sin, atan2, hypot): twiddle table (setup): cos and sin per entry |
| fft.cpp:58 | Fft::create | int | yes | 16 byte vectors |  | not classified (not double) |
| fft.cpp:106 | Fft::inverse | int | yes | 16 byte vectors |  | not classified (not double) |
| fft.cpp:117 | Fft::forward_zero_padded | complex<float> | yes | 16 byte vectors |  | not classified (not double) |

### dsp/fft_bank.cpp

| loop (line) | function | type | vectorised | width | reason (GCC) | kind |
|---|---|---|---|---|---|---|
| fft_bank.cpp:87 | FftBank::create | double | no |  | loop nest containing two or more consecutive inner loops cannot be vectorized | outer loop / nest: table build per FFT size (setup) |
| fft_bank.cpp:106 | FftBank::create | double | no |  | relevant stmt not supported: _11 = cos (angle_88); | libm call (cos, sin, atan2, hypot): twiddle table (setup): cos and sin per entry |
| fft_bank.cpp:110 | FftBank::create | int | yes | 16 byte vectors |  | not classified (not double) |

### dsp/fft_kernel_scalar.cpp

| loop (line) | function | type | vectorised | width | reason (GCC) | kind |
|---|---|---|---|---|---|---|
| fft_kernel_scalar.cpp:34 | fft_transform_scalar | float | yes | 16 byte vectors |  | not classified (not double) |

### dsp/rate_adapter.cpp

| loop (line) | function | type | vectorised | width | reason (GCC) | kind |
|---|---|---|---|---|---|---|
| rate_adapter.cpp:31 | bessel_i0 | double | no |  | unsupported use in stmt. | carried recurrence: Bessel I0 series (setup) |

### dsp/small_linalg.cpp

| loop (line) | function | type | vectorised | width | reason (GCC) | kind |
|---|---|---|---|---|---|---|
| small_linalg.cpp:16 | cholesky_factor | double (norm of complex<double>) | no |  | vectorization is not profitable. [vectorised with -fassociative-math] | reduction (sum): d -= norm(a): sum |
| small_linalg.cpp:22 | cholesky_factor | complex<double> | no |  | loop nest containing two or more consecutive inner loops cannot be vectorized | outer loop / nest: nest over i, inner k loop is a sum |
| small_linalg.cpp:24 | cholesky_factor | complex<double> | no |  | unsupported data-type complex double | reduction (sum): s -= a*conj(a): complex sum |
| small_linalg.cpp:35 | cholesky_solve | complex<double> | yes | 16 byte vectors |  | outer loop / nest: forward substitution, outer i (inner sum depends on i) |
| small_linalg.cpp:37 | cholesky_solve | complex<double> | no |  | unsupported data-type complex double | reduction (sum): s -= l*x: complex sum |
| small_linalg.cpp:41 | cholesky_solve | complex<double> | no |  | loop nest containing two or more consecutive inner loops cannot be vectorized | outer loop / nest: back substitution, outer i |
| small_linalg.cpp:43 | cholesky_solve | complex<double> | no |  | unsupported data-type complex double | reduction (sum): s -= conj(l)*x: complex sum |
| small_linalg.cpp:52 | cholesky_inverse | complex<double> | no |  | loop nest containing two or more consecutive inner loops cannot be vectorized | outer loop / nest: column loop of cholesky_inverse |
| small_linalg.cpp:53 | cholesky_inverse | complex<double> | no |  | relevant stmt not supported: iftmp.6_9 = _59 ? 1.0e+0 : 0.0;; more than one data ref in stmt: *_27 = MEM[(const struct complex &)_30]; | element-wise: unit vector init |
| small_linalg.cpp:56 | cholesky_inverse | complex<double> | no |  | more than one data ref in stmt: *_27 = MEM[(const struct complex &)_30]; | element-wise: strided store of the column |

### fec/interleaver.cpp

| loop (line) | function | type | vectorised | width | reason (GCC) | kind |
|---|---|---|---|---|---|---|
| interleaver.cpp:33 | interleaver_permutation | int | yes | 16 byte vectors |  | not classified (not double) |

### fec/puncture.cpp

| loop (line) | function | type | vectorised | width | reason (GCC) | kind |
|---|---|---|---|---|---|---|
| puncture.cpp:16 | fill_pattern | int | yes | 8 byte vectors |  | not classified (not double) |

### fec/quantise.cpp

| loop (line) | function | type | vectorised | width | reason (GCC) | kind |
|---|---|---|---|---|---|---|
| quantise.cpp:13 | adaptive_scale | double (float input) | no |  | unsupported control flow in loop. | search / min / max: max |llr| with isfinite check and early return |
| quantise.cpp:36 | quantise_with_scale | double (float input) | no |  | unsupported control flow in loop. | control flow / early exit: nearbyint, clamp, early return on non-finite |

### fec/viterbi_kernel_scalar.cpp

| loop (line) | function | type | vectorised | width | reason (GCC) | kind |
|---|---|---|---|---|---|---|
| viterbi_kernel_scalar.cpp:51 | viterbi_acs_scalar | int | yes | 16 byte vectors |  | not classified (not double) |

### rx/blanker.cpp

| loop (line) | function | type | vectorised | width | reason (GCC) | kind |
|---|---|---|---|---|---|---|
| blanker.cpp:43 | blanker_fir_taps | double | no |  | unsupported control flow in loop.; more than one data ref in stmt: *this_23(D).m_state = *other_25(D).m_state; | libm call (cos, sin, atan2, hypot): design of the blanker taps (setup); sin and cos per tap |
| blanker.cpp:50 | blanker_fir_taps | double -> float | yes | 16 byte vectors |  | element-wise: out[i] = float(h[i]/sum) (setup) |
| blanker.cpp:101 | Blanker::create | double | no |  | relevant stmt not supported: _800 = _801 % 4528;; more than one data ref in stmt: MEM[(struct Blanker *)_45(D)].m_state = b.m_state; | libm call (cos, sin, atan2, hypot): mixer table (setup): cos and sin per entry |
| blanker.cpp:355 | Blanker::finish | complex<float> | yes | 16 byte vectors |  | not classified (not double) |

### rx/blanker_kernel_scalar.cpp

| loop (line) | function | type | vectorised | width | reason (GCC) | kind |
|---|---|---|---|---|---|---|
| blanker_kernel_scalar.cpp:23 | blanker_block_power_scalar | int | yes | 8 byte vectors |  | not classified (not double) |

### rx/clock_grid.cpp

| loop (line) | function | type | vectorised | width | reason (GCC) | kind |
|---|---|---|---|---|---|---|
| clock_grid.cpp:26 | clock_grid_pick | double | no |  | unsupported control flow in loop.; more than one data ref in stmt: *this_22(D).m_burst = *other_24(D).m_burst; | search / min / max: second-smallest cost over the grid (isfinite test, compare) |
| clock_grid.cpp:102 | ClockGrid::begin | int | yes | 16 byte vectors, 8 byte vectors |  | not classified (not double) |
| clock_grid.cpp:135 | ClockGrid::cost | double | yes | 16 byte vectors |  | element-wise: m_pos[i] = p0 + step*row |
| clock_grid.cpp:179 | ClockGrid::cost | complex<double> / complex<float> | no |  | unsupported data-type complex double | element-wise: row[j] = Cd(row[j]) / g (complex division), per element |
| clock_grid.cpp:204 | ClockGrid::finish | double | no |  | unsupported control flow in loop.; more than one data ref in stmt: MEM[(struct ClockGridResult *)_19(D)] = D.70240; | control flow / early exit: grid scan: calls cost() for each of the grid points, early error return |

### rx/decimator.cpp

| loop (line) | function | type | vectorised | width | reason (GCC) | kind |
|---|---|---|---|---|---|---|
| decimator.cpp:22 | bessel_i0 | double | no |  | unsupported use in stmt. | carried recurrence: Bessel I0 series: term and sum carried, exit on tolerance (setup, run once) |
| decimator.cpp:38 | decimator_taps | double | no |  | loop nest containing two or more consecutive inner loops cannot be vectorized | outer loop / nest: design of the decimator taps (setup, run once); sin and cos per tap |
| decimator.cpp:47 | decimator_taps | double -> float | yes | 16 byte vectors |  | element-wise: out[i] = float(h[i]/sum) (setup) |

### rx/demap.cpp

| loop (line) | function | type | vectorised | width | reason (GCC) | kind |
|---|---|---|---|---|---|---|
| demap.cpp:15 | axis_levels | double -> float | no |  | relevant stmt not supported: _145 = (float) _141; | element-wise: level[i] = float(double(2i - (count-1))/norm) (constellation level table) |
| demap.cpp:29 | soft_demap | float (double only in the error text) | no |  | GCC printed no reason line for this loop | control flow / early exit: input check with early return |
| demap.cpp:42 | soft_demap | float | yes | 16 byte vectors |  | not classified (not double) |

### rx/demodulator.cpp

| loop (line) | function | type | vectorised | width | reason (GCC) | kind |
|---|---|---|---|---|---|---|
| demodulator.cpp:55 | sinr_of | double (float input) | no |  | relevant stmt not supported: zr_9 = (const double) _8;; more than one data ref in stmt: *this_33(D).m_diag = *.LC0; [vectorised with -fassociative-math] | reduction (sum): sinr_of: num_re, num_im, den, es: four sums |
| demodulator.cpp:64 | sinr_of | double (float input) | no |  | relevant stmt not supported: _40 = (double) _39; [vectorised with -fassociative-math] | reduction (sum): sinr_of: err sum |
| demodulator.cpp:272 | Demodulator::matched_filter | double / float | no |  | loop nest containing two or more consecutive inner loops cannot be vectorized | outer loop / nest: block loop of the CFO-derotated matched filter feed |
| demodulator.cpp:276 | Demodulator::matched_filter | double | no |  | unsupported control flow in loop. | control flow / early exit: phasor anchor every 1024 samples (floor, cos, sin) and inner loop 281 |
| demodulator.cpp:281 | Demodulator::matched_filter | complex<float> with double phasor | no |  | unsupported control flow in loop.; more than one data ref in stmt: v = *_106; | carried recurrence: phasor recursion plus branch on window edge |
| demodulator.cpp:294 | Demodulator::matched_filter | complex<float> | yes | 16 byte vectors |  | not classified (not double) |
| demodulator.cpp:304 | Demodulator::equalise_rows | double / float | no |  | unsupported outerloop form. | outer loop / nest: regressor blocks (inner loops 306 and the eq_regressors call) |
| demodulator.cpp:306 | Demodulator::equalise_rows | double | no |  | GCC printed no reason line for this loop | element-wise: pos_block[i] = a + step*(row) |
| demodulator.cpp:323 | Demodulator::note_half_margin | double | no |  | unsupported control flow in loop. | search / min / max: min of half-window margins (compare) |
| demodulator.cpp:352 | Demodulator::note_tap_margin | double | no |  | unsupported control flow in loop. | search / min / max: min margin over tap counts (compare) |
| demodulator.cpp:385 | Demodulator::header_stage | double | no |  | more than one data ref in stmt: *_217 = MEM[(const struct complex &)_972];; more than one data ref in stmt: *_989 = MEM[(const struct complex &)_987]; | element-wise: hdr_pos[k] = (a + BASE_SPS*k) - first |
| demodulator.cpp:414 | Demodulator::header_stage | complex<double> / complex<float> | no |  | GCC printed no reason line for this loop | outer loop / nest: header_T: pilot loop, inner loop over regressor columns |
| demodulator.cpp:519 | Demodulator::payload_stage | double | yes | 16 byte vectors |  | element-wise: copy of clock costs or NaN |
| demodulator.cpp:523 | Demodulator::payload_stage | double | no |  | unsupported control flow in loop. | search / min / max: second-smallest clock cost (compare) |
| demodulator.cpp:536 | Demodulator::payload_stage | double | no |  | GCC printed no reason line for this loop | element-wise: pos_t[i] = a + step*row |
| demodulator.cpp:570 | Demodulator::payload_stage | complex<double> / complex<float> | no |  | GCC printed no reason line for this loop | outer loop / nest: payload train rows: pilot loop, inner loop over columns |
| demodulator.cpp:698 | Demodulator::demodulate | double | no |  | unsupported control flow in loop. | control flow / early exit: round loop over search cells with break |

### rx/equalizer.cpp

| loop (line) | function | type | vectorised | width | reason (GCC) | kind |
|---|---|---|---|---|---|---|
| equalizer.cpp:24 | scaled_row | complex<double> from complex<float> | no |  | unsupported data-type complex double [vectorised with -fcx-limited-range] | element-wise: scaled_row: fn[j] = Cd(r[j]) * inv_g0 |
| equalizer.cpp:39 | train_core | complex<double> | no |  | unsupported data-type complex double; more than one data ref in stmt: *_86 = w[ncols_137(D)]; | reduction (sum): num += conj(b)*fc, bb += norm(b): sums over rows |
| equalizer.cpp:54 | train_core | complex<double> | no |  | GCC printed no reason line for this loop | element-wise: zero fill |
| equalizer.cpp:56 | train_core | complex<double> | no |  | GCC printed no reason line for this loop | element-wise: zero fill |
| equalizer.cpp:58 | train_core | complex<double> | no |  | loop nest containing two or more consecutive inner loops cannot be vectorized | outer loop / nest: rows loop of the normal equations (inner loops 61, 63) |
| equalizer.cpp:61 | train_core | complex<double> | no |  | loop nest containing two or more consecutive inner loops cannot be vectorized | outer loop / nest: j loop, inner k loop 63 |
| equalizer.cpp:63 | train_core | complex<double> | no |  | unsupported data-type complex double [vectorised with -fcx-limited-range] | element-wise: A[j*p+k] += conj(fn[j])*fn[k]: every A element is its own accumulator, the sum over rows stays in order |
| equalizer.cpp:71 | train_core | complex<double> | no |  | loop nest containing two or more consecutive inner loops cannot be vectorized | outer loop / nest: two passes (ridge refit) |
| equalizer.cpp:72 | train_core | complex<double> | no |  | unsupported outerloop form. | outer loop / nest: j loop, inner k loop 73 |
| equalizer.cpp:73 | train_core | complex<double> | no |  | GCC printed no reason line for this loop | element-wise: M = A + lam I (triangle); GCC vectorised a basic block at line 74 (SLP, 16 bytes) |
| equalizer.cpp:78 | train_core | complex<double> | no |  | complicated access pattern. | outer loop / nest: j loop, inner k loop 80 is a sum |
| equalizer.cpp:80 | train_core | complex<double> | no |  | unsupported data-type complex double | reduction (sum): s += Ai[j,k]*c[k]: complex sum |
| equalizer.cpp:87 | train_core | complex<double> | no |  | loop nest containing two or more consecutive inner loops cannot be vectorized | outer loop / nest: rows loop of residual / PRESS (inner loops 90, 96) |
| equalizer.cpp:90 | train_core | complex<double> | no |  | unsupported data-type complex double | element-wise: scaled_row inlined (see line 24) |
| equalizer.cpp:96 | train_core | complex<double> | no |  | loop nest containing two or more consecutive inner loops cannot be vectorized | outer loop / nest: k loop of the hat-matrix diagonal; inner j loop 98 is a sum, h += is a sum over k |
| equalizer.cpp:98 | train_core | complex<double> | no |  | unsupported data-type complex double | reduction (sum): u += fn[j]*Ai[j,k]: complex sum |
| equalizer.cpp:108 | train_core | double | no |  | complicated access pattern. | reduction (sum): tr += Re Ai[j,j]; contains loop 110 |
| equalizer.cpp:110 | train_core | double | no |  | GCC printed no reason line for this loop [vectorised with -fassociative-math] | reduction (sum): fro2 += norm(Ai[j,k]): sum |
| equalizer.cpp:120 | train_core | complex<double> | no |  | unsupported data-type complex double [vectorised with -fcx-limited-range] | element-wise: w_out[j] = w[j]*inv_g0 |
| equalizer.cpp:160 | eq_regressors | double | no |  | unsupported outerloop form. | outer loop / nest: eq_regressors: rows loop |
| equalizer.cpp:161 | eq_regressors | double | no |  | more than one data ref in stmt: *_48 = D.73835;; more than one data ref in stmt: MEM[(struct EqFit *)_18(D)] = fit; | control flow / early exit: eq_regressors: position check with early error return, then lagrange_at (4 point interpolation) |
| equalizer.cpp:212 | eq_train_select | double | no |  | unsupported control flow in loop. | control flow / early exit: candidates loop, calls train_core, early return |
| equalizer.cpp:219 | eq_train_select | double | no |  | unsupported control flow in loop.; more than one data ref in stmt: *_125 = best_w[best$taps_100]; | control flow / early exit: k loop with branches (try_constant) |
| equalizer.cpp:236 | eq_train_select | complex<double> | yes | 16 byte vectors |  | element-wise: zero fill of weights |
| equalizer.cpp:248 | eq_apply | complex<double> | no |  | unsupported control flow in loop. | outer loop / nest: eq_apply: rows loop |
| equalizer.cpp:250 | eq_apply | double (re, im from complex<float> x complex<double>) | no |  | more than one data ref in stmt: r = *_45;; more than one data ref in stmt: D.74080 = *_53; | reduction (sum): re += rr*w.re - ri*w.im, im += ...: sums over j |

### rx/floor_tracker.cpp

| loop (line) | function | type | vectorised | width | reason (GCC) | kind |
|---|---|---|---|---|---|---|
| floor_tracker.cpp:50 | FloorTracker::add | int | yes | 16 byte vectors |  | not classified (not double) |

### rx/idle_kernel_neon.cpp

| loop (line) | function | type | vectorised | width | reason (GCC) | kind |
|---|---|---|---|---|---|---|
| idle_kernel_neon.cpp:29 | idle_fir_neon | int | yes | 16 byte vectors |  | not classified (not double) |

### rx/idle_kernel_scalar.cpp

| loop (line) | function | type | vectorised | width | reason (GCC) | kind |
|---|---|---|---|---|---|---|
| idle_kernel_scalar.cpp:13 | idle_fir_scalar | int | yes | 8 byte vectors |  | not classified (not double) |
| idle_kernel_scalar.cpp:23 | idle_gate_row_scalar | complex<float> | yes | 16 byte vectors |  | not classified (not double) |
| idle_kernel_scalar.cpp:44 | idle_window_sums_scalar | double (float input) | no |  | relevant stmt not supported: re_50 = (const double) _42; [vectorised with -fassociative-math] | reduction (sum): acc += re^2 + im^2: sum (scalar reference kernel) |
| idle_kernel_scalar.cpp:49 | idle_window_sums_scalar | double (float input) | no |  | unsupported use in stmt. | reduction (sum): running window energy: acc += new - old, carried over the loop (scalar reference kernel) |

### rx/idle_search.cpp

| loop (line) | function | type | vectorised | width | reason (GCC) | kind |
|---|---|---|---|---|---|---|
| idle_search.cpp:46 | IdleSearch::gate_edge | double | no |  | unsupported control flow in loop. | control flow / early exit: hypothesis loop with early return |

### rx/matched_filter.cpp

| loop (line) | function | type | vectorised | width | reason (GCC) | kind |
|---|---|---|---|---|---|---|
| matched_filter.cpp:33 | MatchedFilter::create | complex<float> | yes | 16 byte vectors |  | not classified (not double) |
| matched_filter.cpp:43 | MatchedFilter::run | complex<float> | yes | 16 byte vectors |  | not classified (not double) |
| matched_filter.cpp:56 | mf_direct | double | no |  | unsupported control flow in loop. | outer loop / nest: mf_direct (direct form reference): outer loop over outputs |
| matched_filter.cpp:58 | mf_direct | double (float taps) | no |  | relevant stmt not supported: ht_32 = (const double) _4; [vectorised with -fassociative-math] | reduction (sum): re += ht*x_re, im += ht*x_im: sums over the taps (mf_direct) |

### rx/power_edges.cpp

| loop (line) | function | type | vectorised | width | reason (GCC) | kind |
|---|---|---|---|---|---|---|
| power_edges.cpp:62 | PowerEdges::window_edges | double | no |  | unsupported use in stmt. | search / min / max: max_after over the sums (compare) |
| power_edges.cpp:66 | PowerEdges::window_edges | double | yes | 16 byte vectors |  | element-wise: m_r[i] = after / max(before, floor) |
| power_edges.cpp:113 | PowerEdges::window_edges | int | yes | 16 byte vectors, 8 byte vectors |  | not classified (not double) |
| power_edges.cpp:115 | PowerEdges::window_edges | int | yes | 16 byte vectors, 8 byte vectors |  | not classified (not double) |
| power_edges.cpp:118 | PowerEdges::window_edges | int | yes | 16 byte vectors, 8 byte vectors |  | not classified (not double) |

### rx/refine.cpp

| loop (line) | function | type | vectorised | width | reason (GCC) | kind |
|---|---|---|---|---|---|---|
| refine.cpp:37 | mf_output | complex<float> | yes | 8 byte vectors |  | not classified (not double) |
| refine.cpp:105 | Refiner::refine | double / float | no |  | unsupported control flow in loop. | outer loop / nest: derotation: blocks of 1024 with phasor recursion (inner loop 112) |
| refine.cpp:112 | Refiner::refine | complex<float> with double phasor | no |  | more than one data ref in stmt: v = *_221;; more than one data ref in stmt: m = MEM[(const struct complex &)_279]; | carried recurrence: phasor recursion cr, ci carried from sample to sample (dependent chain, not a sum) |
| refine.cpp:125 | Refiner::refine | double | no |  | more than one data ref in stmt: m = MEM[(const struct complex &)_279]; | outer loop / nest: offset loop o (inner loop 127 is a sum) |
| refine.cpp:127 | Refiner::refine | double (float input) | no |  | more than one data ref in stmt: m = MEM[(const struct complex &)_279]; | reduction (sum): re += m*p.re + ..., im += ...: sums over the preamble |
| refine.cpp:153 | Refiner::refine | complex<float> (mf_output), double | no |  | more than one data ref in stmt: p = MEM[(const struct complex &)_311]; | control flow / early exit: calls mf_output (float 513-tap loop at line 37, vectorised) per symbol; phase accumulation |
| refine.cpp:164 | Refiner::refine | complex<float>, double | no |  | unsupported control flow in loop. | control flow / early exit: same for header pilots; branch |
| refine.cpp:174 | Refiner::refine | double | no |  | unsupported control flow in loop. | libm call (cos, sin, atan2, hypot): atan2 and phase unwrap with branches |
| refine.cpp:194 | Refiner::refine | double / int | yes | 16 byte vectors |  | element-wise: pos[2+j] = pilot[j], w2[2+j] = 1.0 (init) |
| refine.cpp:199 | Refiner::refine | double | no |  | GCC printed no reason line for this loop [vectorised with -fassociative-math] | reduction (sum): sw, sx, sy, sxx, sxy: five sums (weighted line fit) |

### rx/search.cpp

| loop (line) | function | type | vectorised | width | reason (GCC) | kind |
|---|---|---|---|---|---|---|
| search.cpp:87 | BurstSearch::create | double | no |  | relevant stmt not supported: _7 = cos (_6); | libm call (cos, sin, atan2, hypot): cos, sin table (setup) |
| search.cpp:91 | BurstSearch::create | double | no |  | loop nest containing two or more consecutive inner loops cannot be vectorized | outer loop / nest: band weight setup per hypothesis |
| search.cpp:93 | BurstSearch::create | double | no |  | relevant stmt not supported: _16 = (double) _15; | libm call (cos, sin, atan2, hypot): cos and sin per tap (setup) |
| search.cpp:100 | BurstSearch::create | double | no |  | data ref analysis failed: _23 = wcos[k_113]; | reduction (sum): re, im over n taps (gather from the cos/sin table, index (n*bin) % N) (setup) |
| search.cpp:110 | BurstSearch::create | double -> float | yes | 16 byte vectors |  | element-wise: band weight normalisation (setup) |
| search.cpp:135 | BurstSearch::rank_hypotheses | double | no |  | complicated access pattern. | outer loop / nest: band power per hypothesis (inner loop 138) |
| search.cpp:138 | BurstSearch::rank_hypotheses | double (float input) | no |  | relevant stmt not supported: _23 = (double) _22; [vectorised with -fassociative-math] | reduction (sum): sa += w*|a|^2, sb += w*|b|^2: two sums |
| search.cpp:168 | BurstSearch::rotator | double / float | no |  | unsupported control flow in loop. | outer loop / nest: rotation blocks (inner loop 175) |
| search.cpp:175 | BurstSearch::rotator | complex<float> with double phasor | no |  | unsupported use in stmt. | carried recurrence: phasor recursion: cr, ci carried (output narrowed to float) |
| search.cpp:243 | BurstSearch::fine | int | yes | 8 byte vectors |  | not classified (not double) |
| search.cpp:274 | BurstSearch::cells | float / double | no |  | loop nest containing two or more consecutive inner loops cannot be vectorized | outer loop / nest: peak picking nest |
| search.cpp:370 | BurstSearch::search_ranked | float / double | no |  | unsupported control flow in loop. | control flow / early exit: candidate maps loop with continue / break |

### rx/tracking.cpp

| loop (line) | function | type | vectorised | width | reason (GCC) | kind |
|---|---|---|---|---|---|---|
| tracking.cpp:59 | unwrap_angles | double | no |  | unsupported control flow in loop. | libm call (cos, sin, atan2, hypot): unwrap_angles: atan2 + running correction (carried value `previous`) |
| tracking.cpp:86 | track_normalise | complex<double> / complex<float> | yes | 16 byte vectors |  | element-wise: track_normalise: divide(z, gain), narrowed to float, per element |
| tracking.cpp:223 | PilotTracker::advance | complex<double> | no |  | more than one data ref in stmt: *_88 = *_90; | element-wise: advance: m_r[k] = divide(z, ref) (complex division per element) plus copies |
| tracking.cpp:258 | PilotTracker::estimate_ramp | int | yes | 16 byte vectors, 8 byte vectors |  | not classified (not double) |
| tracking.cpp:272 | PilotTracker::estimate_ramp | complex<double> -> complex<float> | yes | 16 byte vectors |  | element-wise: narrowing copy of m_r into the FFT input |
| tracking.cpp:274 | PilotTracker::estimate_ramp | complex<float> | yes | 16 byte vectors |  | not classified (not double) |
| tracking.cpp:287 | PilotTracker::estimate_ramp | double | no |  | unsupported use in stmt. | search / min / max: argmax of |spectrum|^2 (first maximum), keeps runner-up |
| tracking.cpp:315 | PilotTracker::estimate_ramp | complex<double> | no |  | unsupported data-type complex double | libm call (cos, sin, atan2, hypot): q = r * exp(-j rho pos): cos and sin per element |
| tracking.cpp:335 | PilotTracker::local_fit | double | no |  | unsupported control flow in loop. | outer loop / nest: local_fit: window loop over pilots i (inner loop 340) |
| tracking.cpp:340 | PilotTracker::local_fit | double / complex<double> | no |  | more than one data ref in stmt: y = MEM[(const struct complex &)_50]; | reduction (sum): sx, sxx, sy, sxy: sums over the window (w points) |
| tracking.cpp:365 | PilotTracker::expand_pilots | double | no |  | GCC printed no reason line for this loop | libm call (cos, sin, atan2, hypot): expand_pilots: hypot, cos, sin per pilot |
| tracking.cpp:379 | PilotTracker::expand_all | double | no |  | relevant stmt not supported: _116 = cos (arg_117);; unsupported control flow in loop. | libm call (cos, sin, atan2, hypot): expand_all: interpolation with a position pointer j advanced in a while loop, cos and sin per symbol |
| tracking.cpp:439 | PilotTracker::track_at_pilots | complex<double> -> complex<float> | yes | 16 byte vectors |  | element-wise: narrowing copy of the gain at the pilots |
| tracking.cpp:448 | PilotTracker::leave_one_out | double | yes | 16 byte vectors |  | reduction (sum): leave_one_out: sum_loo, sum_e, sum_h (three sums); GCC reports it vectorised in the copy inlined into track_adaptive, with 16 byte vectors |
| tracking.cpp:473 | PilotTracker::track_adaptive | double | no |  | unsupported control flow in loop. | control flow / early exit: track_adaptive: loop over half-window candidates |
| tracking.cpp:516 | PilotTracker::payload_track | double | no |  | relevant stmt not supported: _50 = (double) _49; [vectorised with -fassociative-math] | reduction (sum): ref_power += |ref|^2: sum |
| tracking.cpp:533 | PilotTracker::global_fit | complex<double> | yes | 16 byte vectors |  | element-wise: sums[k] = 0 |
| tracking.cpp:535 | PilotTracker::global_fit | complex<double> | no |  | unsupported control flow in loop. | outer loop / nest: global_fit: pilot loop, inner loop 540 over the grid |
| tracking.cpp:540 | PilotTracker::global_fit | complex<double> | no |  | unsupported control flow in loop. | carried recurrence: sums[k] += w*phasor, phasor advanced by a recurrence and re-anchored every GRID_ANCHOR points; cos and sin at the anchors |
| tracking.cpp:551 | PilotTracker::global_fit | double | no |  | unsupported control flow in loop. | search / min / max: argmax of |sums| |
| tracking.cpp:559 | PilotTracker::global_fit | double | no |  | unsupported control flow in loop. | search / min / max: runner-up search |
| tracking.cpp:572 | PilotTracker::global_fit | complex<double> | no |  | unsupported data-type complex double | reduction (sum): total += w*exp(-j rho x): complex sum with cos and sin per element |
| tracking.cpp:590 | PilotTracker::track_global | complex<double> | no |  | unsupported data-type complex double | libm call (cos, sin, atan2, hypot): gain[n] = a*exp(j rho n): cos and sin per element |
| tracking.cpp:606 | PilotTracker::pilot_noise | complex<double> | no |  | relevant stmt not supported: _66 = (double) _65; | reduction (sum): sum += |divide(z, g) - ref|^2: sum |
| tracking.cpp:625 | PilotTracker::header_track | complex<double> | no |  | unsupported data-type complex double | reduction (sum): sum += ... with cos and sin per element |
| tracking.cpp:638 | PilotTracker::header_track | complex<double> | no |  | relevant stmt not supported: _179 = (double) _178; | reduction (sum): sum += |divide(z, gp) - ref|^2: sum |
| tracking.cpp:649 | PilotTracker::header_track | complex<double> | no |  | unsupported data-type complex double | libm call (cos, sin, atan2, hypot): header_track: gain at pilots, branch, cos and sin |
| tracking.cpp:678 | PilotTracker::header_track | complex<double> | no |  | unsupported data-type complex double | libm call (cos, sin, atan2, hypot): gain[n] = a*exp(j rho n): cos and sin per element |

## Notes and limits

- GCC reports "unsupported data-type complex double" for most loops that multiply or divide std::complex<double>; for sums GCC prints the first statement it cannot handle, not the reduction as such (hence the experiment above).
- Loops marked "(setup)" run once when the object is created, not per burst.
- `mf_direct` (matched_filter.cpp) and `idle_kernel_scalar.cpp` are the specification / reference code; the product uses the FFT matched filter and the NEON idle kernel.
- small_linalg.cpp:35: GCC prints "inner-loop count not invariant" for one copy and "vectorized, versioned for aliasing" for another; the log does not say which part of the loop was vectorised and what element type the vector holds. Not analysed further.
- tracking.cpp:448 (three double sums) is reported vectorised without associative flags. The log does not say how GCC forms the sums; the assembly was not inspected. Whether the result is bit-identical to the scalar loop was not tested.
- Equalizer line 74: GCC reports "basic block part vectorized using 16 byte vectors" (SLP, re and im of one complex<double> together), 10 times in the log; the statement belongs to the loop at line 73.
- Raw GCC logs: `<scratchpad>/vec/*.all` (not committed).
