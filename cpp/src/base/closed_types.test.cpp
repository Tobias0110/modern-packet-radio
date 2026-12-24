// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Closed integer types Id, SampleIndex, SampleCount (cpp-style-guide.md 3.8 section 5.11; task 0095 D.2): what does not compile (compile-time
// checks below) and the arithmetic and ordering at run time.
//
// Negative compile checks: C++17 has no requires-expression, so the "requires-style" check is the detection idiom of test code: a trait that is
// true when an expression is well-formed (std::void_t over decltype of the expression), asserted false with static_assert for every combination
// that must not compile and true for the ones that must. A wrong operator added to closed_types.h makes this file fail to build.
#include "base/closed_types.h"

#include <cstdint>
#include <type_traits>
#include <utility>

#include "test_framework.h"

using namespace modem;
using namespace test_framework;

namespace {

template <typename A, typename B, typename = void> struct CanEqual : std::false_type {};
template <typename A, typename B> struct CanEqual<A, B, std::void_t<decltype(std::declval<A>() == std::declval<B>())>> : std::true_type {};
template <typename A, typename B, typename = void> struct CanNotEqual : std::false_type {};
template <typename A, typename B> struct CanNotEqual<A, B, std::void_t<decltype(std::declval<A>() != std::declval<B>())>> : std::true_type {};
template <typename A, typename B, typename = void> struct CanLess : std::false_type {};
template <typename A, typename B> struct CanLess<A, B, std::void_t<decltype(std::declval<A>() < std::declval<B>())>> : std::true_type {};
template <typename A, typename B, typename = void> struct CanAdd : std::false_type {};
template <typename A, typename B> struct CanAdd<A, B, std::void_t<decltype(std::declval<A>() + std::declval<B>())>> : std::true_type {};
template <typename A, typename B, typename = void> struct CanSub : std::false_type {};
template <typename A, typename B> struct CanSub<A, B, std::void_t<decltype(std::declval<A>() - std::declval<B>())>> : std::true_type {};
template <typename A, typename B> using SubType = decltype(std::declval<A>() - std::declval<B>());
template <typename A, typename B> using AddType = decltype(std::declval<A>() + std::declval<B>());

struct OtherTag;
using OtherId = Id<OtherTag, uint16_t>;

}  // namespace

// sizes and plain-data properties
static_assert(sizeof(AddressHash) == sizeof(uint16_t) && sizeof(SsidCode) == sizeof(uint8_t), "an Id is as large as its representation");
static_assert(sizeof(DeviceSample) == 8 && sizeof(DeviceSampleCount) == 8 && sizeof(CoreSample) == 8 && sizeof(CoreSampleCount) == 8,
              "positions and counts are one int64_t");
static_assert(std::is_trivially_copyable<AddressHash>::value && std::is_trivially_copyable<DeviceSample>::value
                  && std::is_trivially_copyable<DeviceSampleCount>::value,
              "trivially copyable (a SeqlockCell or a memcpy of a struct holding one)");
static_assert(std::is_copy_assignable<AddressHash>::value && std::is_copy_assignable<DeviceSample>::value, "assigned like an integer");

// construction is explicit; the default is zero
static_assert(!std::is_convertible<uint16_t, AddressHash>::value, "no implicit AddressHash from uint16_t");
static_assert(!std::is_convertible<int64_t, DeviceSample>::value, "no implicit DeviceSample from int64_t");
static_assert(!std::is_convertible<int64_t, DeviceSampleCount>::value, "no implicit DeviceSampleCount from int64_t");
static_assert(!std::is_convertible<AddressHash, uint16_t>::value, "no conversion of an AddressHash to its integer (value() only)");
static_assert(!std::is_convertible<DeviceSample, int64_t>::value, "no conversion of a DeviceSample to its integer (index() only)");
static_assert(AddressHash().value() == 0 && DeviceSample().index() == 0 && CoreSampleCount().count() == 0, "zero default");

// Id: == and != with itself only; no order, no arithmetic; not against a plain integer or another Id
static_assert(CanEqual<AddressHash, AddressHash>::value && CanNotEqual<AddressHash, AddressHash>::value, "AddressHash == / != AddressHash");
static_assert(!CanEqual<AddressHash, uint16_t>::value && !CanEqual<uint16_t, AddressHash>::value, "AddressHash == uint16_t does not compile");
static_assert(!CanNotEqual<AddressHash, uint16_t>::value, "AddressHash != uint16_t does not compile");
static_assert(!CanEqual<AddressHash, OtherId>::value, "two Ids of different tags (same representation) do not compare");
static_assert(!CanEqual<AddressHash, SsidCode>::value && !CanEqual<SsidCode, uint8_t>::value, "AddressHash, SsidCode and uint8_t do not mix");
static_assert(!CanLess<AddressHash, AddressHash>::value, "no order on an Id");
static_assert(!CanAdd<AddressHash, AddressHash>::value && !CanSub<SsidCode, SsidCode>::value, "no arithmetic on an Id");

// SampleIndex / SampleCount: the listed operations between values of one clock
static_assert(std::is_same<AddType<DeviceSample, DeviceSampleCount>, DeviceSample>::value, "index + count -> index");
static_assert(std::is_same<SubType<DeviceSample, DeviceSampleCount>, DeviceSample>::value, "index - count -> index");
static_assert(std::is_same<SubType<DeviceSample, DeviceSample>, DeviceSampleCount>::value, "index - index -> count");
static_assert(std::is_same<AddType<DeviceSampleCount, DeviceSampleCount>, DeviceSampleCount>::value, "count + count -> count");
static_assert(std::is_same<SubType<DeviceSampleCount, DeviceSampleCount>, DeviceSampleCount>::value, "count - count -> count");
static_assert(CanLess<DeviceSample, DeviceSample>::value && CanLess<CoreSampleCount, CoreSampleCount>::value, "positions and counts are ordered");
static_assert(!CanAdd<DeviceSample, DeviceSample>::value, "position + position does not compile");
static_assert(!CanAdd<DeviceSampleCount, DeviceSample>::value, "count + position does not compile (position + count only)");
static_assert(!CanEqual<DeviceSample, DeviceSampleCount>::value && !CanLess<DeviceSample, DeviceSampleCount>::value,
              "a position does not compare with a count");
// mixing the clocks
static_assert(!CanEqual<DeviceSample, CoreSample>::value && !CanLess<DeviceSample, CoreSample>::value, "device and core positions do not compare");
static_assert(!CanSub<DeviceSample, CoreSample>::value, "device - core position does not compile");
static_assert(!CanAdd<DeviceSample, CoreSampleCount>::value && !CanSub<CoreSample, DeviceSampleCount>::value,
              "a position of one clock + a count of the other does not compile");
static_assert(!CanAdd<DeviceSampleCount, CoreSampleCount>::value && !CanEqual<DeviceSampleCount, CoreSampleCount>::value,
              "counts of the two clocks do not mix");
// plain integers
static_assert(!CanAdd<DeviceSample, int64_t>::value && !CanAdd<DeviceSampleCount, int64_t>::value, "no + with a plain integer");
static_assert(!CanEqual<DeviceSample, int64_t>::value && !CanLess<DeviceSampleCount, int64_t>::value, "no comparison with a plain integer");
// usable in constant expressions
static_assert((DeviceSample(10) + DeviceSampleCount(5)).index() == 15 && (DeviceSample(10) - DeviceSample(4)).count() == 6, "constexpr");

static TestSuite closed_types_suite("ClosedTypes", [](Tester& it) {
    it("an Id equals an Id of the same tag and value and nothing else", [] {
        const AddressHash a(0x1234), b(0x1234), c(0xFFFF);
        expect_true("a == b", a == b);
        expect_true("!(a != b)", !(a != b));
        expect_true("a != c", a != c);
        expect_true("!(a == c)", !(a == c));
        expect_equals("value()", 0x1234, a.value());
        expect_equals("SsidCode value()", 41, SsidCode(41).value());
        AddressHash assigned;
        expect_true("zero default", assigned == AddressHash(0));
        assigned = c;
        expect_true("assigned like an integer", assigned == c);
    });
    it("position plus or minus a count is a position, two positions give their distance", [] {
        const DeviceSample t(1000);
        const DeviceSampleCount d(250);
        expect_equals("t + d", 1250, (t + d).index());
        expect_equals("t - d", 750, (t - d).index());
        expect_equals("(t + d) - t", 250, ((t + d) - t).count());
        expect_equals("t - (t + d)", -250, (t - (t + d)).count());
        expect_equals("d + d", 500, (d + d).count());
        expect_equals("d - d - d", -250, (d - d - d).count());
        const int64_t big = int64_t{1} << 40;   // a position beyond 32 bits (the armhf width bug of update 82)
        expect_equals("large position", big + 7, (DeviceSample(big) + DeviceSampleCount(7)).index());
        expect_equals("large distance", big, (DeviceSample(big) - DeviceSample(0)).count());
        const CoreSample c = CoreSample(5) + CoreSampleCount(3);
        expect_equals("core clock alike", 8, c.index());
    });
    it("the six comparisons order positions and counts", [] {
        const DeviceSample a(-3), b(7), b2(7);
        expect_true("a < b", a < b);
        expect_true("a <= b", a <= b);
        expect_true("b <= b2", b <= b2);
        expect_true("b > a", b > a);
        expect_true("b >= b2", b >= b2);
        expect_true("!(b < b2)", !(b < b2));
        expect_true("!(b > b2)", !(b > b2));
        expect_true("b == b2", b == b2);
        expect_true("a != b", a != b);
        const DeviceSampleCount x(-1), y(2);
        expect_true("x < y", x < y);
        expect_true("x <= x", x <= x);
        expect_true("y > x", y > x);
        expect_true("y >= y", y >= y);
        expect_true("x != y", x != y);
        expect_true("!(x == y)", !(x == y));
    });
});
