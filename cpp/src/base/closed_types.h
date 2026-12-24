// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// Closed integer types (cpp-style-guide.md 3.8 section 5.11; task 0095 D.2): an integer that may only be compared or combined with its own kind.
//   Id<Tag, Rep>          an identity (an address hash, an SSID code): ==, != and nothing else
//   SampleCount<Clock>    a number of samples of one clock (a distance, a duration): count + count, count - count, the six comparisons
//   SampleIndex<Clock>    a position in the sample stream of one clock: index + count, index - count -> index, index - index -> count, the six
//                         comparisons
// The operators are hidden friends (found only through an argument of the type), so a value of another tag or clock, or a plain integer, never
// matches one: comparing an AddressHash with a uint16_t, a DeviceSample with a CoreSample, or adding two positions does not compile. Construction
// from the plain integer is explicit, the default is zero (a plain-data struct holding one can be value-initialised), and the plain value is taken
// out only at a boundary (packing a frame, a C interface, a log line, the binding) with value() / count() / index(). Each type is exactly as large
// as its representation and trivially copyable; it keeps the compiler-generated copy constructor and copy assignment like an integer (we write no
// operator=), so a struct field of such a type is assigned as before. From one clock to the other only through the rate adapter's functions
// (dsp/rate_adapter.h), never by taking index() out and wrapping it again.
// The project's tags and aliases (AddressHash, SsidCode, DeviceSample, DeviceSampleCount, CoreSample, CoreSampleCount) are declared in forward.h.
// Arithmetic is int64_t without an overflow check: a sample position of a stream at 226.4 kS/s reaches 2^62 after about 640 000 years.
#ifndef MODEM_BASE_CLOSED_TYPES_H
#define MODEM_BASE_CLOSED_TYPES_H

#include <cstdint>
#include <type_traits>

#include "forward.h"

namespace modem {

template <typename Tag, typename Rep> class Id {
public:
    constexpr Id() : m_value(0) {
        static_assert(std::is_integral<Rep>::value && std::is_unsigned<Rep>::value, "an Id is represented by an unsigned integer of stated width");
        static_assert(sizeof(Id) == sizeof(Rep), "an Id is exactly as large as its representation");
    }
    constexpr explicit Id(Rep value) : m_value(value) {}
    constexpr Rep value() const { return m_value; }   // the plain integer, at a boundary only

    friend constexpr bool operator==(Id a, Id b) { return a.m_value == b.m_value; }
    friend constexpr bool operator!=(Id a, Id b) { return a.m_value != b.m_value; }

private:
    Rep m_value;
};

template <typename Clock> class SampleCount {
public:
    constexpr SampleCount() : m_count(0) { static_assert(sizeof(SampleCount) == sizeof(int64_t), "a SampleCount is one int64_t"); }
    constexpr explicit SampleCount(int64_t count) : m_count(count) {}
    constexpr int64_t count() const { return m_count; }   // the plain integer, at a boundary only

    friend constexpr SampleCount operator+(SampleCount a, SampleCount b) { return SampleCount(a.m_count + b.m_count); }
    friend constexpr SampleCount operator-(SampleCount a, SampleCount b) { return SampleCount(a.m_count - b.m_count); }
    friend constexpr bool operator==(SampleCount a, SampleCount b) { return a.m_count == b.m_count; }
    friend constexpr bool operator!=(SampleCount a, SampleCount b) { return a.m_count != b.m_count; }
    friend constexpr bool operator<(SampleCount a, SampleCount b) { return a.m_count < b.m_count; }
    friend constexpr bool operator<=(SampleCount a, SampleCount b) { return a.m_count <= b.m_count; }
    friend constexpr bool operator>(SampleCount a, SampleCount b) { return a.m_count > b.m_count; }
    friend constexpr bool operator>=(SampleCount a, SampleCount b) { return a.m_count >= b.m_count; }

private:
    int64_t m_count;
};

template <typename Clock> class SampleIndex {
public:
    constexpr SampleIndex() : m_index(0) { static_assert(sizeof(SampleIndex) == sizeof(int64_t), "a SampleIndex is one int64_t"); }
    constexpr explicit SampleIndex(int64_t index) : m_index(index) {}
    constexpr int64_t index() const { return m_index; }   // the plain integer, at a boundary only

    friend constexpr SampleIndex operator+(SampleIndex a, SampleCount<Clock> d) { return SampleIndex(a.m_index + d.count()); }
    friend constexpr SampleIndex operator-(SampleIndex a, SampleCount<Clock> d) { return SampleIndex(a.m_index - d.count()); }
    friend constexpr SampleCount<Clock> operator-(SampleIndex a, SampleIndex b) { return SampleCount<Clock>(a.m_index - b.m_index); }
    friend constexpr bool operator==(SampleIndex a, SampleIndex b) { return a.m_index == b.m_index; }
    friend constexpr bool operator!=(SampleIndex a, SampleIndex b) { return a.m_index != b.m_index; }
    friend constexpr bool operator<(SampleIndex a, SampleIndex b) { return a.m_index < b.m_index; }
    friend constexpr bool operator<=(SampleIndex a, SampleIndex b) { return a.m_index <= b.m_index; }
    friend constexpr bool operator>(SampleIndex a, SampleIndex b) { return a.m_index > b.m_index; }
    friend constexpr bool operator>=(SampleIndex a, SampleIndex b) { return a.m_index >= b.m_index; }

private:
    int64_t m_index;
};

}  // namespace modem

#endif
