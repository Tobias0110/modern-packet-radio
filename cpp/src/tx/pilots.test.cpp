// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
#include "tx/pilots.h"

#include <cmath>

#include "base/buffer.h"
#include "modem_constants.h"
#include "test_framework.h"
#include "tx/mapper.h"

using namespace modem;
using namespace test_framework;
typedef std::complex<float> Cf;

static TestSuite pilots_suite("Pilots", [](Tester& it) {
    it("the pilot mask puts a pilot first, one at least every spacing symbols and one last", [] {
        // Layout rule of the frame: a pilot before data symbol 0, one every `spacing` symbols, one closing pilot
        for (int32_t spacing = 2; spacing <= 72; spacing += (spacing < 8 ? 1 : 8)) {
            for (int32_t n_data = 0; n_data <= 200; n_data += 7) {
                const int32_t length = pilot_block_length(n_data, spacing);
                Buffer<uint8_t> mask = assert_ok("Buffer of the pilot mask", Buffer<uint8_t>::create(length));
                expect_true("pilot_mask(n_data, spacing, mask.span()).has_value()", pilot_mask(n_data, spacing, mask.span()).has_value());
                int32_t ones = 0;
                int32_t data_between = 0;   // data symbols since the last pilot
                for (int32_t i = 0; i < length; i++) {
                    ones += mask[i];
                    if (mask[i] == 1) {
                        expect_true("at most spacing - 1 data symbols between two pilots", data_between <= spacing - 1);
                        data_between = 0;
                    } else {
                        data_between++;
                    }
                }
                expect_equals("symbols that are not pilots equal the data symbols", n_data, length - ones);
                expect_equals("the first symbol is a pilot", 1, mask[0]);
                expect_equals("the last symbol is a pilot", 1, mask[length - 1]);
            }
        }
        expect_equals("pilot block length of the 182 header data symbols", HEADER_SYMBOLS_WITH_PILOTS, pilot_block_length(182, PILOT_SPACING));   // the header block of the frame
        expect_equals("pilot block length of one data symbol at spacing 16", 3, pilot_block_length(1, 16));
    });
    it("pilot values have the corner amplitude, a PRBS-9 sign pattern of period 511 and a bad bits-per-symbol is an error", [] {
        // Pilots: +-corner x (1 + j) / sqrt 2, signs from PRBS-9 (first bits 1 1 1 1 1 0 ...: the stage vector begins + + + + + -, so bit 0 -> +)
        for (int32_t bps = 2; bps <= 6; bps += 2) {
            Buffer<Cf> v = assert_ok("Buffer of 1100 pilot values", Buffer<Cf>::create(1100));
            expect_true("pilot_values(bps, v.span()).has_value()", pilot_values(bps, v.span()).has_value());
            const double component = corner_amplitude(bps) * std::sqrt(0.5);
            for (int32_t k = 0; k < v.size(); k++) {
                expect_near("pilot component equals the corner amplitude over sqrt 2", component, std::fabs(v[k].real()), 1e-6);
                expect_true("a pilot has equal real and imaginary parts", v[k].real() == v[k].imag());
            }
            for (int32_t k = 0; k + 511 < v.size(); k++)
                expect_true("the pilot values repeat after 511", v[k] == v[k + 511]);   // period 511
            expect_true("signs of the first pilots: + + + + + -", v[0].real() > 0 && v[4].real() > 0 && v[5].real() < 0);
            int32_t negatives = 0;
            for (int32_t k = 0; k < 511; k++)
                negatives += v[k].real() < 0 ? 1 : 0;
            expect_equals("negative pilots in one period", 256, negatives);   // a PRBS-9 period has 256 ones and 255 zeros
        }
        Buffer<Cf> v = assert_ok("Buffer of 2 pilot values", Buffer<Cf>::create(2));
        expect_true("pilot_values(8, v.span()).is_error()", pilot_values(8, v.span()).is_error());
    });
    it("pilots are inserted where the mask says and an empty block is a single pilot", [] {
        Buffer<Cf> data = assert_ok("Buffer of 20 data symbols", Buffer<Cf>::create(20));
        for (int32_t i = 0; i < 20; i++)
            data[i] = Cf(static_cast<float>(i + 1), -static_cast<float>(i + 1));
        const int32_t spacing = 8;
        const int32_t length = pilot_block_length(20, spacing);
        expect_equals("pilot block length of 20 data symbols at spacing 8", 20 + 3 + 1, length);
        Buffer<Cf> out = assert_ok("Buffer of the pilot block", Buffer<Cf>::create(length));
        Buffer<uint8_t> mask = assert_ok("Buffer of the pilot mask", Buffer<uint8_t>::create(length));
        expect_true("insert_pilots(data.const_span(), 2, spacing, out.span()).has_value()", insert_pilots(data.const_span(), 2, spacing, out.span()).has_value());
        expect_true("pilot_mask(20, spacing, mask.span()).has_value()", pilot_mask(20, spacing, mask.span()).has_value());
        Buffer<Cf> pilots = assert_ok("Buffer of 4 pilots", Buffer<Cf>::create(4));
        expect_true("pilot_values(2, pilots.span()).has_value()", pilot_values(2, pilots.span()).has_value());
        int32_t next_data = 0;
        int32_t next_pilot = 0;
        for (int32_t i = 0; i < length; i++) {
            if (mask[i] == 1)
                expect_true("a masked symbol is the next pilot value", out[i] == pilots[next_pilot++]);
            else
                expect_true("an unmasked symbol is the next data symbol", out[i] == data[next_data++]);
        }
        expect_equals("data symbols used", 20, next_data);
        expect_equals("pilots used", 4, next_pilot);
        // an empty block is a single pilot
        Buffer<Cf> one = assert_ok("Buffer of one symbol", Buffer<Cf>::create(1));
        expect_true("insert_pilots(Span<const Cf>(), 4, 16, one.span()).has_value()", insert_pilots(Span<const Cf>(), 4, 16, one.span()).has_value());
        Buffer<Cf> first = assert_ok("Buffer of one pilot", Buffer<Cf>::create(1));
        expect_true("pilot_values(4, first.span()).has_value()", pilot_values(4, first.span()).has_value());
        expect_true("the single pilot of an empty block is the first pilot value", one[0] == first[0]);
    });
    it("a bad spacing or bits per symbol is an error and a wrong output size aborts", [] {
        Buffer<Cf> out = assert_ok("Buffer of 40 symbols", Buffer<Cf>::create(40));
        Buffer<Cf> data = assert_ok("Buffer of 20 data symbols", Buffer<Cf>::create(20));
        Buffer<uint8_t> mask = assert_ok("Buffer of a 40 symbol mask", Buffer<uint8_t>::create(40));
        expect_true("insert_pilots(data.const_span(), 2, 1, out.slice(0, 22)).is_error()", insert_pilots(data.const_span(), 2, 1, out.slice(0, 22)).is_error());      // spacing
        expect_true("insert_pilots(data.const_span(), 3, 8, out.slice(0, 24)).is_error()", insert_pilots(data.const_span(), 3, 8, out.slice(0, 24)).is_error());      // bits per symbol
        assert_aborts("insert_pilots(data.const_span(), 2, 8, out.slice(0, 23)).is_error()", "insert_pilots: output size is not pilot_block_length(n_data, spacing)", [&] { (void)insert_pilots(data.const_span(), 2, 8, out.slice(0, 23)).is_error(); });      // output size
        assert_aborts("pilot_mask(20, 8, mask.slice(0, 20)).is_error()", "pilot_mask: output size is not pilot_block_length(n_data, spacing)", [&] { (void)pilot_mask(20, 8, mask.slice(0, 20)).is_error(); });
        expect_true("pilot_mask(-1, 8, mask.slice(0, 1)).is_error()", pilot_mask(-1, 8, mask.slice(0, 1)).is_error());
    });
});
