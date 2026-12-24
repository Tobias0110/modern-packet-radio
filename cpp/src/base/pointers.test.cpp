// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The four pointer types OwnPtr, NullableOwnPtr, NonNull, Nullable (cpp-style-guide.md 5.6; task 0087 A.5): what compiles and what does not (type traits),
// the operations, ownership and destruction, and one test per abort with its message text.
#include "base/pointers.h"

#include <cstddef>
#include <cstdint>
#include <type_traits>

#include "test_framework.h"

using namespace modem;
using namespace test_framework;

namespace {
struct Counted {
    explicit Counted(int32_t v, int32_t* counter) : value(v), destroyed(counter) {}
    Counted(Counted&& other) : value(other.value), destroyed(other.destroyed) { other.destroyed = nullptr; }
    ~Counted() {
        if (destroyed != nullptr)
            (*destroyed)++;
    }
    int32_t value;
    int32_t* destroyed;   // test code: a raw pointer to the counter of the test
};

OwnPtr<Counted> make(int32_t value, int32_t* destroyed) {
    auto made = OwnPtr<Counted>::create_from(Counted(value, destroyed));
    assert_true("create_from succeeds", made.has_value());
    return made.release_value();
}
}  // namespace

// NonNull: never from null, never from a temporary, only explicitly from a pointer or an owner
static_assert(!std::is_constructible<NonNull<int32_t>, std::nullptr_t>::value, "NonNull cannot be built from nullptr");
static_assert(!std::is_constructible<NonNull<int32_t>, int32_t*>::value, "NonNull cannot be built from a raw pointer (from_pointer checks)");
static_assert(!std::is_convertible<int32_t*, NonNull<int32_t>>::value, "no implicit conversion from a raw pointer");
static_assert(!std::is_constructible<NonNull<int32_t>, int32_t&&>::value, "NonNull cannot be built from a temporary");
static_assert(!std::is_default_constructible<NonNull<int32_t>>::value, "NonNull has no default constructor (no null state)");
static_assert(std::is_constructible<NonNull<int32_t>, int32_t&>::value && std::is_convertible<int32_t&, NonNull<int32_t>>::value,
              "NonNull is built implicitly from a reference");
static_assert(std::is_constructible<NonNull<Counted>, const OwnPtr<Counted>&>::value && !std::is_convertible<const OwnPtr<Counted>&, NonNull<Counted>>::value,
              "NonNull comes from an OwnPtr explicitly only");
static_assert(std::is_convertible<NonNull<int32_t>, NonNull<const int32_t>>::value, "NonNull<T> converts to NonNull<const T>");
static_assert(!std::is_convertible<NonNull<const int32_t>, NonNull<int32_t>>::value, "NonNull<const T> does not convert to NonNull<T>");
static_assert(!std::is_convertible<NonNull<int32_t>, NonNull<int64_t>>::value, "no conversion between element types");
static_assert(std::is_trivially_copyable<NonNull<int32_t>>::value, "NonNull is copied freely");
// Nullable
static_assert(std::is_default_constructible<Nullable<int32_t>>::value && std::is_convertible<std::nullptr_t, Nullable<int32_t>>::value,
              "Nullable may be null, also from nullptr");
static_assert(std::is_convertible<int32_t*, Nullable<int32_t>>::value && std::is_convertible<NonNull<int32_t>, Nullable<int32_t>>::value,
              "Nullable is built implicitly from a raw pointer and from a NonNull");
static_assert(!std::is_convertible<Nullable<int32_t>, NonNull<int32_t>>::value && !std::is_constructible<NonNull<int32_t>, Nullable<int32_t>>::value,
              "a Nullable becomes a NonNull only by get()");
static_assert(std::is_convertible<Nullable<int32_t>, Nullable<const int32_t>>::value && !std::is_convertible<Nullable<const int32_t>, Nullable<int32_t>>::value,
              "Nullable<T> converts to Nullable<const T> only");
// the owning types: move only, no raw adoption, no release
static_assert(!std::is_default_constructible<OwnPtr<Counted>>::value, "OwnPtr has no default constructor (never null)");
static_assert(!std::is_copy_constructible<OwnPtr<Counted>>::value && !std::is_copy_assignable<OwnPtr<Counted>>::value &&
                  !std::is_move_assignable<OwnPtr<Counted>>::value && std::is_move_constructible<OwnPtr<Counted>>::value,
              "OwnPtr is move-constructible only");
static_assert(!std::is_constructible<OwnPtr<Counted>, Counted*>::value && !std::is_constructible<NullableOwnPtr<Counted>, Counted*>::value,
              "no owning pointer is built from a raw pointer");
static_assert(!std::is_copy_constructible<NullableOwnPtr<Counted>>::value && !std::is_copy_assignable<NullableOwnPtr<Counted>>::value &&
                  !std::is_move_assignable<NullableOwnPtr<Counted>>::value && std::is_move_constructible<NullableOwnPtr<Counted>>::value,
              "NullableOwnPtr is move-constructible only");
static_assert(std::is_default_constructible<NullableOwnPtr<Counted>>::value && std::is_convertible<OwnPtr<Counted>&&, NullableOwnPtr<Counted>>::value,
              "NullableOwnPtr is null by default and takes an OwnPtr implicitly");
static_assert(!std::is_convertible<NullableOwnPtr<Counted>&&, OwnPtr<Counted>>::value && !std::is_constructible<OwnPtr<Counted>, NullableOwnPtr<Counted>&&>::value,
              "a NullableOwnPtr becomes an OwnPtr only by take()");
// the nullable types have no operator-> (style guide 5.6): every access passes get()
template <typename P, typename = void> struct HasArrow : std::false_type {};
template <typename P> struct HasArrow<P, decltype((void)std::declval<const P&>().operator->())> : std::true_type {};
static_assert(HasArrow<NonNull<Counted>>::value && HasArrow<OwnPtr<Counted>>::value, "the never-null types have operator-> (the detector works)");
static_assert(!HasArrow<Nullable<Counted>>::value && !HasArrow<NullableOwnPtr<Counted>>::value, "the nullable types have no operator->");

static TestSuite pointers_suite("Pointers", [](Tester& it) {
    it("NonNull views a referenced object, copies and compares by identity, converts to const", [] {
        int32_t a = 5;
        int32_t b = 5;
        NonNull<int32_t> view(a);
        NonNull<int32_t> copy = view;
        view.ref() = 7;
        expect_equals("write through the view", 7, a);
        expect_true("the copy is the same object", copy.is_same(view));
        expect_true("an equal value elsewhere is another object", !view.is_same(NonNull<int32_t>(b)));
        expect_true("raw() is the address", view.raw() == &a && &view.ref() == &a);
        NonNull<const int32_t> read_only = view;
        expect_equals("read through const", 7, *read_only.raw());
    });
    it("NonNull::from_pointer accepts a pointer and aborts on null", [] {
        int32_t a = 3;
        expect_true("from a valid pointer", NonNull<int32_t>::from_pointer(&a).raw() == &a);
        assert_aborts("from_pointer(nullptr)", "NonNull::from_pointer: null pointer", [] { NonNull<int32_t>::from_pointer(nullptr); });
    });
    it("Nullable is null by default, holds a pointer or a NonNull, gets a NonNull and clears", [] {
        int32_t a = 9;
        Nullable<int32_t> none;
        expect_true("default is null", none.is_null() && none.raw() == nullptr);
        Nullable<int32_t> from_nullptr = nullptr;
        expect_true("from nullptr is null", from_nullptr.is_null());
        Nullable<int32_t> from_raw = &a;
        expect_true("from a raw pointer", !from_raw.is_null() && from_raw.raw() == &a);
        Nullable<int32_t> from_view = NonNull<int32_t>(a);
        expect_true("from a NonNull", from_view.get().is_same(NonNull<int32_t>(a)));
        Nullable<const int32_t> read_only = from_view;
        expect_equals("converted to const", 9, read_only.get().ref());
        from_view.clear();
        expect_true("cleared", from_view.is_null());
    });
    it("Nullable::get on null aborts", [] {
        assert_aborts("get() of a null Nullable", "Nullable::get on a null pointer", [] {
            Nullable<int32_t> none;
            none.get();
        });
    });
    it("OwnPtr owns one object, gives a NonNull view and destroys the object once", [] {
        int32_t destroyed = 0;
        {
            OwnPtr<Counted> owner = make(11, &destroyed);
            expect_equals("value through ->", 11, owner->value);
            expect_equals("value through ref()", 11, owner.ref().value);
            NonNull<Counted> view(owner);
            expect_true("the view is the object", &view.ref() == &owner.ref());
            OwnPtr<Counted> moved(std::move(owner));
            expect_equals("the moved-to owner holds the object", 11, moved->value);
            expect_true("the address is stable across the move", &moved.ref() == &view.ref());
            expect_equals("nothing destroyed yet", 0, destroyed);
        }
        expect_equals("destroyed exactly once (a moved-from OwnPtr destroys nothing)", 1, destroyed);
    });
    it("a moved-from OwnPtr aborts on use in debug builds", [] {
        int32_t destroyed = 0;
        assert_aborts("operator-> after a move", "OwnPtr::operator-> after a move", [&destroyed] {
            OwnPtr<Counted> owner = make(1, &destroyed);
            OwnPtr<Counted> moved(std::move(owner));
            (void)owner->value;
        });
        assert_aborts("ref() after a move", "OwnPtr::ref after a move", [&destroyed] {
            OwnPtr<Counted> owner = make(1, &destroyed);
            OwnPtr<Counted> moved(std::move(owner));
            owner.ref();
        });
    }).tag("debug");
    it("NullableOwnPtr is null by default, takes an OwnPtr, moves and clears", [] {
        int32_t destroyed = 0;
        NullableOwnPtr<Counted> slot;
        expect_true("default is null", slot.is_null());
        slot.set(make(1, &destroyed));
        expect_true("filled", !slot.is_null());
        {
            const NonNull<Counted> object = slot.get();   // checked once, used twice (style guide 5.6)
            expect_equals("value through get()", 1, object->value);
            object->value = 10;
            expect_equals("a write through the NonNull reaches the owned object", 10, slot.get()->value);
        }
        slot.set(make(2, &destroyed));
        expect_equals("set destroys the current object", 1, destroyed);
        expect_equals("the new object", 2, slot.get()->value);
        NullableOwnPtr<Counted> other(std::move(slot));
        expect_true("the source of a move is null", slot.is_null());
        expect_equals("the target holds the object", 2, other.get()->value);
        expect_equals("a move destroys nothing", 1, destroyed);
        other.clear();
        expect_true("cleared", other.is_null());
        expect_equals("clear destroys now", 2, destroyed);
        other.clear();
        expect_equals("clearing a null slot is harmless", 2, destroyed);
        NullableOwnPtr<Counted> from_owner(make(3, &destroyed));
        expect_equals("built from an OwnPtr", 3, from_owner.get()->value);
    });
    it("NullableOwnPtr::take hands the object to an OwnPtr and becomes null", [] {
        int32_t destroyed = 0;
        {
            NullableOwnPtr<Counted> slot = make(4, &destroyed);
            Counted* address = &slot.get().ref();
            OwnPtr<Counted> owner = slot.take();
            expect_true("the slot is null", slot.is_null());
            expect_true("the object did not move", &owner.ref() == address);
            expect_equals("the value", 4, owner->value);
            expect_equals("nothing destroyed by take", 0, destroyed);
        }
        expect_equals("destroyed once, by the OwnPtr", 1, destroyed);
        NullableOwnPtr<Counted> refill;
        refill.set(make(5, &destroyed));
        expect_equals("the destructor of a filled slot destroys", 1, destroyed);
    });
    it("NullableOwnPtr aborts: get() and take() on null (all builds)", [] {
        assert_aborts("get() of a null slot", "NullableOwnPtr::get on a null pointer", [] {
            NullableOwnPtr<Counted> slot;
            slot.get();
        });
        assert_aborts("take() of a null slot", "NullableOwnPtr::take on a null pointer", [] {
            NullableOwnPtr<Counted> slot;
            slot.take();
        });
    });
    it("each pointer type holds exactly one pointer", [] {
        expect_equals("NonNull", sizeof(void*), sizeof(NonNull<Counted>));
        expect_equals("Nullable", sizeof(void*), sizeof(Nullable<Counted>));
        expect_equals("OwnPtr", sizeof(void*), sizeof(OwnPtr<Counted>));
        expect_equals("NullableOwnPtr", sizeof(void*), sizeof(NullableOwnPtr<Counted>));
    });
});
