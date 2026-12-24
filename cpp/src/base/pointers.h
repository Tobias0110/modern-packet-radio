// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Tobias Ecker and Matthias Preymann
// The four pointer types of cpp-style-guide.md 5.6: OwnPtr (owning, never null), NullableOwnPtr (owning, may be null), NonNull (view, never null),
// Nullable (view, may be null). Null checks that guard a dereference are fatal() in all builds; the debug check (a moved-from OwnPtr) is
// MODULE_ASSERT. Neither nullable type has an operator-> (style guide 3.4, 5.6): every access passes get(). Task 0087 A.5, task 0089 A.1.
#ifndef MODEM_BASE_POINTERS_H
#define MODEM_BASE_POINTERS_H

#include <cstddef>
#include <new>
#include <type_traits>
#include <utility>

#include "base/check.h"
#include "base/error_or.h"
#include "forward.h"   // OwnPtr and NullableOwnPtr refer to each other

namespace modem {

// A view of one object that is never null. Raw pointer underneath: the same lifetime caution as Span.
template <typename T> class NonNull {
public:
    NonNull(T& object) : m_pointer(&object) {}   // implicit: a reference cannot be null
    NonNull(T&&) = delete;                       // a temporary would dangle at once
    explicit NonNull(const OwnPtr<T>& owner) : m_pointer(&owner.ref()) {}   // no check: an OwnPtr is never null
    static NonNull from_pointer(T* pointer) {
        if (pointer == nullptr)
            fatal("NonNull::from_pointer: null pointer");
        return NonNull(pointer, FromChecked());
    }
    NonNull(const NonNull&) = default;           // copies are not checked again
    NonNull& operator=(const NonNull&) = default;
    // implicit NonNull<T> -> NonNull<const T>
    template <typename U, typename = typename std::enable_if<std::is_same<const U, T>::value && !std::is_same<U, T>::value>::type>
    NonNull(const NonNull<U>& other) : m_pointer(other.raw()) {}

    T* operator->() const { return m_pointer; }
    T& ref() const { return *m_pointer; }
    T* raw() const { return m_pointer; }         // for C interfaces only
    bool is_same(NonNull other) const { return m_pointer == other.m_pointer; }   // no operator==

private:
    struct FromChecked {};
    NonNull(T* pointer, FromChecked) : m_pointer(pointer) {}
    T* m_pointer;
};

// A view of one object that may be absent.
template <typename T> class Nullable {
public:
    Nullable() : m_pointer(nullptr) {}
    Nullable(T* pointer) : m_pointer(pointer) {}                // implicit: a raw pointer may be null
    Nullable(NonNull<T> pointer) : m_pointer(pointer.raw()) {}  // implicit
    Nullable(const Nullable&) = default;
    Nullable& operator=(const Nullable&) = default;
    // implicit Nullable<T> -> Nullable<const T>
    template <typename U, typename = typename std::enable_if<std::is_same<const U, T>::value && !std::is_same<U, T>::value>::type>
    Nullable(const Nullable<U>& other) : m_pointer(other.raw()) {}

    bool is_null() const { return m_pointer == nullptr; }
    NonNull<T> get() const {
        if (m_pointer == nullptr)
            fatal("Nullable::get on a null pointer");
        return NonNull<T>::from_pointer(m_pointer);
    }
    T* raw() const { return m_pointer; }
    void clear() { m_pointer = nullptr; }

private:
    T* m_pointer;
};

// Unique owner of a heap object that may be absent. Holds the pointer and does the freeing; OwnPtr wraps one.
template <typename T> class NullableOwnPtr {
public:
    NullableOwnPtr() : m_pointer(nullptr) {}
    NullableOwnPtr(OwnPtr<T>&& owner) : m_pointer(owner.m_inner.m_pointer) { owner.m_inner.m_pointer = nullptr; }   // takes over; gives up the guarantee
    NullableOwnPtr(NullableOwnPtr&& other) : m_pointer(other.m_pointer) { other.m_pointer = nullptr; }
    NullableOwnPtr(const NullableOwnPtr&) = delete;
    NullableOwnPtr& operator=(const NullableOwnPtr&) = delete;
    NullableOwnPtr& operator=(NullableOwnPtr&&) = delete;
    ~NullableOwnPtr() { delete m_pointer; }

    bool is_null() const { return m_pointer == nullptr; }
    NonNull<T> get() const {                     // no operator->: every access passes this null check (style guide 5.6)
        if (m_pointer == nullptr)
            fatal("NullableOwnPtr::get on a null pointer");
        return NonNull<T>::from_pointer(m_pointer);
    }
    void set(OwnPtr<T>&& owner) {
        T* incoming = owner.m_inner.m_pointer;
        owner.m_inner.m_pointer = nullptr;
        T* old = m_pointer;
        m_pointer = incoming;
        delete old;
    }
    OwnPtr<T> take() {
        if (m_pointer == nullptr)
            fatal("NullableOwnPtr::take on a null pointer");
        return OwnPtr<T>(std::move(*this));
    }
    void clear() {
        T* old = m_pointer;
        m_pointer = nullptr;
        delete old;
    }

private:
    friend class OwnPtr<T>;
    T* m_pointer;
};

// Unique owner of a heap object, never null: no default constructor, no is_null(), no clear(). The one empty state C++ cannot rule out is
// "moved from": such an OwnPtr may only be destroyed, and debug builds assert it.
template <typename T> class OwnPtr {
public:
    // The one allocation: moves the value to the heap (set-up only).
    static ErrorOr<OwnPtr> create_from(T&& value) {
        T* pointer = new (std::nothrow) T(std::move(value));
        if (pointer == nullptr)
            return Error{ErrorCode::OUT_OF_MEMORY, String::format("OwnPtr: out of memory for %zu bytes", sizeof(T))};
        NullableOwnPtr<T> inner;
        inner.m_pointer = pointer;
        return OwnPtr(std::move(inner));
    }
    OwnPtr(OwnPtr&& other) : m_inner(std::move(other.m_inner)) {}   // other is left empty and may only be destroyed
    OwnPtr(const OwnPtr&) = delete;
    OwnPtr& operator=(const OwnPtr&) = delete;
    OwnPtr& operator=(OwnPtr&&) = delete;
    ~OwnPtr() = default;

    T* operator->() const {
        MODULE_ASSERT(!m_inner.is_null(), "OwnPtr::operator-> after a move");
        return m_inner.m_pointer;
    }
    T& ref() const {
        MODULE_ASSERT(!m_inner.is_null(), "OwnPtr::ref after a move");
        return *m_inner.m_pointer;
    }

private:
    friend class NullableOwnPtr<T>;
    explicit OwnPtr(NullableOwnPtr<T>&& inner) : m_inner(std::move(inner)) {}
    NullableOwnPtr<T> m_inner;
};

static_assert(sizeof(NonNull<int>) == sizeof(int*) && sizeof(Nullable<int>) == sizeof(int*) && sizeof(NullableOwnPtr<int>) == sizeof(int*) &&
                  sizeof(OwnPtr<int>) == sizeof(int*),
              "each pointer type holds exactly one pointer");

}  // namespace modem

#endif
