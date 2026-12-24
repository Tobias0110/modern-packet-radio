# C++ style guide for real-time data-processing modules used from Python

Status: agreed, **version 3.8 of 2026-12-17** (version 1 2026-10-30, version 2 2026-11-03, version 3 2026-11-26,
versions 3.1 and 3.2 2026-12-05, version 3.3 2026-12-06, version 3.4 2026-12-08, version 3.5 2026-12-09, versions 3.6
and 3.7 2026-12-12). Author: Matthias, on behalf of the project lead (Tobias). Written while the repository stood at
`main` as uploaded on 2026-11-22 (latest task 0076, 2026-11-20); the guide itself does not depend on that state.
Companion document for this repository: `porting-guide.md`. Versions 3.1 and 3.2 were written against commit `13a7c5d`
(task 0082), version 3.3 against `cd1be1f` (task 0085), version 3.4 against the state of task 0087, version 3.5 against
the state of task 0089, versions 3.6 and 3.7 against the state of task 0090, version 3.8 against the state of task 0094.
The changes are listed in section 12.

**This guide is a specification, not a suggestion.** It fixes the language subset, the base data types and the
containers. Setting it is the responsibility of the guide's author; changes need only the author's approval. The porting
agent works within it. Reasons are given so that the rules are easier to apply, not to open them for negotiation.

The guide applies to any C++ module that does data-driven, real-time processing and is called from Python: a library of
computation with a thin CPython binding, with I/O, control logic and user interface left to Python. A rule given without
a reason is a convention: follow it for consistency. Cases the guide does not cover follow section 11.

---

## 1 Style in one paragraph

Not all authors of such modules are familiar with C++, so the code is written in a **"C with classes" style, kind of**.
It is **not C code with a `.cpp` extension**: classes own their data and clean up after themselves, methods sit with the
data they work on, errors are typed values, and views and buffers replace bare pointer-and-length pairs. It is **also
not idiomatic modern C++** built on template mechanics where the compiler does the heavy lifting, **and not the
Java-like style** of deep inheritance and polymorphism. The guide aims for a middle ground: explicit data, explicit
control flow, explicit error handling, few abstractions, each of them small and easy to read.

---

## 2 Language

### 2.1 Standard and compiler settings
- C++17. A newer standard only when a concrete need arises; record the reason.
- **Our own code** always compiles with strict warnings as errors: `-Wall -Wextra -Wpedantic -Wshadow -Werror`. Code that
  needs a compiler extension is rewritten instead (strict pedantic errors are valued more than the syntax sugar of an
  extension). Named exceptions: the GCC vector extensions inside SIMD kernels (section 8.2), the compiler builtins of
  the test framework (section 9.3), and the GNU statement expression inside the `TRY` macro (4.3), marked
  `__extension__` so that `-Wpedantic` accepts it; nowhere else.
- **Third-party code** is built as its vendor documents it. Its headers, and `Python.h`, are included as system headers
  (`-isystem`), so that their warnings do not break the strict build of our own code.
- C++ unit tests run with AddressSanitizer and UndefinedBehaviorSanitizer.

### 2.2 Not used, with the reasons
| Feature | Reason |
|---|---|
| Inheritance and virtual functions | complexity, traceability when reading the code, and not needed for this kind of module. Composition is used instead |
| Lambdas (outside test code) | compile-time complexity of the templated function objects that lambdas are made of |
| Exceptions and RTTI (`throw`, `try`, `dynamic_cast`, `typeid`), outside test code | code size, speed, and error handling that is explicit and visible in the code |
| Templates of our own, except the base types of section 5 | compile time, and the complexity of template compile errors |
| Operator overloading, except the operators listed in 2.5 | not needed, and a contentious feature of C++ |
| The standard template library (containers, `std::string`, algorithms, iostreams, smart pointers, `std::function`, `std::optional`, `std::variant`), outside test code | costly template libraries; our own small containers replace them |

Test code has its own, wider rules (section 9.3).

### 2.3 Standard library: the exceptions
- `std::complex<float>` and `std::complex<double>` as the complex number types (their operators are the library's).
- `std::move`, placement new from `<new>`, and `<type_traits>` for `static_assert` checks inside the base types.
- `ptrdiff_t` and `size_t` from `<cstddef>`, **only** for sizes of and indices into objects in memory (the base
  containers of section 5) and at C interfaces (2.8).
- `<atomic>`, for the lock-free rings and counters of the `BurstTransceiver` layer and for `SeqlockCell` (5.10).
- The C headers through their C++ names: `<cstdint>`, `<cstddef>`, `<cstring>`, `<cmath>`, `<cstdio>`, `<cstdlib>`,
  `<cstdarg>`, `<climits>`, `<cfloat>`, `<ctime>`.
- C-style functions for anything that looks like I/O or text: `snprintf`, `vsnprintf`, `fprintf(stderr, ...)`,
  `memcpy`, `memset`.

### 2.4 Templates
Templates appear only in the base types of section 5 (`Buffer`, `Span`, `ErrorOr` with its `ErrorOr<void>`
specialisation, `Optional`, `Matrix`, `MatrixSpan`, `OwnPtr`, `NullableOwnPtr`, `NonNull`, `Nullable`, the `FuncPointer`
alias, `SeqlockCell`, the closed integer types `Id`, `SampleIndex` and `SampleCount`, and the array-length parameter of
`String::from_literal`). Inside them: no SFINAE, no variadic templates, no type
lists, no expression templates, no heavy compile-time evaluation. Third-party libraries may be built on heavy templates;
that is their design, we use them without copying it.

### 2.5 Operators and conversions
- **Operators we define**, and no others:
  - `operator[]` on `Buffer`, `Span` and `String` (debug-checked);
  - `operator->` on `OwnPtr` and `NonNull`, the two pointer types that are never null. The nullable ones (`Nullable`,
    `NullableOwnPtr`) have no `operator->` (5.6);
  - the operators of the closed integer types (5.11): `==` and `!=` on `Id`; on `SampleIndex` and `SampleCount` the
    six comparisons and the `+` / `-` that 5.11 lists, between values of the same clock only;
  - `==` and `!=` on a **small value struct**: a plain-data struct (2.9) that stands for one value and is compared as a
    whole, field by field (for example `Callsign`, the eight bytes of a source field). They are written by hand as
    free functions next to the struct (C++17 cannot generate them). No ordering, no arithmetic, and not on classes.

  Two-dimensional access uses methods (`at(r, c)`, `row(r)[c]`, section 5.5): C++17 has no two-argument `operator[]`,
  and `operator()` is not used.
- Copy and move assignment are deleted (`= delete`) in our classes; objects are moved by constructors. Exception: the
  two small non-owning pointer types `NonNull` and `Nullable` keep the compiler-generated copy constructor and copy
  assignment (we write no `operator=` for them).
- **Implicit conversions** exist only as converting *constructors*, only towards a non-owning view of the same data with
  equal or fewer rights, and only where the conversion copies fields and nothing else: `Span<T>` to `Span<const T>`,
  `MatrixSpan<T>` to `MatrixSpan<const T>`, `NonNull<T>` to `NonNull<const T>`, `NonNull<T>` to `Nullable<T>`, `T*` to
  `Nullable<T>`, `T&` to `NonNull<T>`. One owning conversion is implicit as well, because it only gives up a
  guarantee: moving an `OwnPtr<T>` into a `NullableOwnPtr<T>`. No conversion operators. The "to const" conversions are
  written as a constructor template with a `static_assert` (no SFINAE), which also rejects any other conversion with a
  readable message:
  ```cpp
  template <typename U> Span(const Span<U>& other) : m_data(other.data()), m_size(other.size()) {
      static_assert(std::is_same<const U, T>::value, "only Span<T> -> Span<const T>");
  }
  ```
- **Handing out a view of owned data is always explicit**: `buffer.span()`, `matrix.view()`, `NonNull<T>(own_ptr)`.
  From that call on the reader must think about lifetime and ownership; the explicit call makes that visible. Expensive
  copies are never implicit.

### 2.6 Macros
Macros are used only for include guards, the assert macros of section 5.8, and feature tests (`__ARM_NEON` and the
like). Any other macro needs the guide author's approval by name and is listed here. Approved:
- `STAGE_BEGIN(timers, id)` / `STAGE_END(timers)`: the stage timers, which must disappear completely from the
  compilation when timing is off; no alternative is as simple.
- `TRY(expression)` in `base/error_or.h` (4.3): "return the error, or hand out the value". It replaces the local
  `TRY_ASSIGN` and `DEMOD_TRY` macros of the `rx/` files, which are removed.

### 2.7 Other language rules
- `auto` is allowed to avoid repeating long type names (`auto result = parse_header(bytes);`). Spell the type out where
  it matters for meaning or cost, e.g. numeric literals (`auto x = 0.5;` is a `double`).
- **No raw pointers, so that null safety is visible in every type.** Parameters that must not be null are references,
  arrays are `Span` (or `MatrixSpan`), and wherever a reference does not fit (stored, reseatable, optional or owning
  pointers, also optional parameters such as a trace or timer pointer) the pointer types of section 5.6 are used. The
  complete list of exceptions:
  - C interfaces (CPython, third-party C libraries), at the call itself;
  - inside the base types (`Buffer`, `Span`, `String`, `Matrix`, the pointer types themselves, `data()` and `raw()`);
  - local variables of an inner loop or SIMD kernel that take `data()` of a span for its duration (intrinsics load
    through pointers); never stored, never passed on except to an intrinsic;
  - `const char*` for NUL-terminated static text (`status_name`, `error_code_name`, `fatal`, string literals);
  - function pointers as `FuncPointer<Signature>` (5.7).
- **References (`T&`, `const T&`, `T&&`) only as function parameters and return types.** Never as local variables,
  members or range-for variables: an alias of an object inside a function body is either the object itself (use the
  member directly) or a pointer type of section 5.6 (`NonNull<State> s(m_state);` and `s->`), so that every indirection
  is visible as `->`. Test code is exempt (9.3; lambdas capture by reference).
- `constexpr` constants and simple `constexpr` functions; `enum class` with an explicit underlying type; `const`
  wherever it applies.
- No recursion, no `goto`, **no global mutable state** (section 7.1).
- **Unintuitive implementation details always carry a comment**: wrapping arithmetic, a sign-bit test instead of a
  signed comparison, a deliberately different order of operations, a bound that comes from a measurement.

### 2.8 Numeric types
- Floating point: **`float` first**; `double` only where the computation needs it. Do not make everything as wide as
  possible "to be safe".
- **Every integer has a stated width:** `int8_t` .. `int64_t` and `uint8_t` .. `uint64_t` from `<cstdint>`. The
  machine word is not the same on every target (`long` and `ptrdiff_t` are 32 bits on armhf and 64 bits on AArch64),
  so a type whose width follows the machine is not used for values: no `int`, `short`, `long`, `long long`, `unsigned`,
  and no `char` as a number. Choose the width the value needs: wider where a value can outgrow it (an absolute sample
  counter of a long stream), the exact width for protocol fields (`uint8_t`, `uint16_t`, `uint32_t`).
- **Also not through library functions** whose result type follows the machine: `std::lround`, `std::lrint`,
  `std::labs`, `strtol` and the like return `long`. Use the 64-bit forms (`std::llround`, `std::llrint`, `strtoll`) and
  convert to the stated type with an explicit, checked cast. (Task 0094: `std::lround` cut a bound of 2^40 to 2^31 on
  armhf.)
- **The only exceptions:** `ptrdiff_t` / `size_t` for sizes of and indices into objects in memory, whose range is the
  address space by definition (2.3); and C interfaces (`int` results of `snprintf`, `__LINE__`, `argc`, `pthread` and
  ALSA calls), converted to a stated type at the call.
- **Values that may only meet their own kind get a closed type** (5.11): addresses and SSID codes, and the sample
  positions and counts of each clock. The plain integer is taken out only at a boundary (packing a frame, a C
  interface, a log line, the binding).

### 2.9 Structs and classes
- **A struct is open data** whose fields and layout are part of an interface or cannot change arbitrarily (protocol
  fields, configurations, results, records). All fields are public; a struct has no hidden fields, no private methods
  and no invariants of its own. Default member initialisers are allowed. Functions that act on a struct are its methods.
- **A class is an abstraction**: a subsystem, an algorithm, an owner of resources. It keeps its fields private (prefix
  `m_`) and protects its invariants. Once a type has an invariant to protect, it is a class.
- Objects are built by **composition**: a class holds other objects as members, never derives from them.
- Free functions for computation that has no state of its own (including the arithmetic kernels, section 5.5 and 8.2);
  classes for things that own data.
- **A class does not hand out views of its own internals where it can offer the operation itself** (prefer
  `builder.render_block(out)` to returning a state object that views the builder's buffers). Where such a view is
  unavoidable (iterators, render states), the declaring header states the lifetime ("valid until the next call of ..."),
  and the review package lists the case. C++ cannot express these lifetime relations; they are decided one by one.

### 2.10 Constructors
- **Constructors are simple data-population sites**: they store arguments and move members into place. Anything that
  can fail or does work (allocating memory, computing tables, validating input) goes into a
  `static ErrorOr<T> create(...)` function, which then calls the (usually private) constructor. *Reason: explicit error
  handling (section 4); a constructor cannot return an error.*
- **Classes that own memory are move-only**: copy constructor and copy/move assignment `= delete`, move constructor
  defined. *Reason: avoid copies to begin with.*

---

## 3 Memory

### 3.1 The rule
- **No dynamic memory on the processing path.** A function or method that runs during data processing does not call
  `new` or `malloc`, and does not call any function that does, directly or further down its call graph. Buffers have
  fixed sizes, known from the configuration and the maximum data sizes, and are reused for every call.
- **Moving objects is always allowed**, also on the processing path (a move copies fields, it does not allocate).
  Ownership may be handed over during processing by moving an `OwnPtr` or a cloned `String`.
- **Dynamic memory is allowed at initialisation and configuration**, and in helper functionality such as error
  reporting: an object allocates everything it needs once, in its `create` function, and releases it in its destructor.
  Scratch and temporary buffers are created the same way.
- **Reconfiguring means creating a new instance** with the new configuration; the old one is destroyed. There is no
  re-allocation inside a running instance.
- **Error paths may allocate.** Once an error is reported to Python the call is not real time any more, so formatting an
  error message (section 4) is allowed to allocate. Expected outcomes are not errors (section 4.4) and do not allocate.

### 3.2 Why a call-graph rule and no run-time check
The rule splits the code into two parts: set-up code that allocates, and processing code that reads like microcontroller
code, working only in buffers that exist already. That is the goal. The rule is trivial to comply with and easy to check
by reading the code (a code-review agent can check it semantically), so no run-time allocation counters or guards are
used.

### 3.3 Dependencies on the processing path
Calls into third-party libraries are part of our call graph. On the processing path, libraries are used only in their
documented non-allocating ways (for example transforms that are handed a work buffer we created). We do not verify the
internals of the libraries; we do not call their allocating features ourselves.

### 3.4 Tables
- **Fixed constant tables** (sequences, trellis tables, filter taps of a fixed design) are computed once: in the
  `create()` of the instance that uses them, or at compile time (`constexpr`, or generated constant arrays). Nothing is
  built lazily on first use and nothing is built behind a lock. Compile-time tables may be shared read-only by all
  instances; tables built in `create()` belong to their instance.
- **Tables that depend on a run-time size** (for example a permutation per codeword length) are not built "once for all
  sizes": they are built in `create()` for the configured sizes, or computed per call into scratch made in `create()`.

### 3.5 Details
- Raw memory is obtained with `new`/`delete` (for example `::operator new(bytes, std::align_val_t(alignment),
  std::nothrow)` and the matching `::operator delete`), not `malloc`/`free`, and only inside the base types.
- No variable-length arrays, no `alloca`. **Stack objects: about 512 bytes as a guideline**; larger ones are decided
  case by case and listed in the review package.

---

## 4 Errors

Three kinds of things can go wrong, and each has exactly one way of being reported:

| Kind | Examples | Reported as |
|---|---|---|
| **Failure:** the call could not do its job | an invalid configuration or argument value, out of memory, a capacity exceeded, not supported | an `Error` in `ErrorOr<T>` (4.1 to 4.3) |
| **Outcome:** the call did its job and reports what it found | nothing found, the CRC failed, the header is not decodable; everything caused by data from the air | a status in the returned value (4.4) |
| **Programming error:** the calling code is wrong | an index out of range, reading a value that is not there, an output buffer too small, two sizes that must match and do not, methods called in the wrong order | an abort with a message (4.6) |

Every operation that can fail returns `ErrorOr<T>`; functions without a value on success return `ErrorOr<void>`. A
function that cannot fail, but can only meet programming errors, returns `T` or `void`.

### 4.1 `ErrorCode`
- One `enum class ErrorCode : uint16_t` for the whole module, grouped by subsystem. A code exists for each distinct
  failure a caller may want to tell apart, not for each message.
- The enum and its table of names are **generated from one list** by the project's constants generator, with a drift
  test (as for the protocol constants). No macro tricks.
- **Test utilities have codes of their own**, in a group of the same list: `TEST_`-prefixed duplicates of the general
  codes they need (for example `TEST_ARGUMENT_OUT_OF_RANGE` next to `ARGUMENT_OUT_OF_RANGE`), so that a failure of a
  test helper (a file that cannot be read, JSON that does not parse) is never mistaken for one of the module. Library
  code never uses them.

### 4.2 `Error`
```cpp
class Error {
public:
    Error(ErrorCode code);                        // code only: no allocation
    Error(ErrorCode code, String message);        // code plus a formatted message
    ErrorCode code() const;
    bool has_message() const;
    String message() const;                       // "NAME: message", or "Error code: NAME" when there is no message
    Error reword(String context) const;           // same code; context in front of the old message (see below)
private:
    String m_message;                             // may be empty
    ErrorCode m_code;                             // always set
};
```
- The code is required, the message optional. `message()` builds its text on demand (it may allocate: error path).
- **The code name is added only by `message()`**, at the very end, never stored in the message text.
- **Add context where it helps the reader of the message.** A caller that knows something the callee's message does
  not say (which stage, which round or codeword, which configuration field, which file, which instance) adds it with
  `reword` instead of passing the error on unchanged. This holds in particular where an error leaves a subsystem
  (a `create()` of the module, a stage of the demodulator, the `BurstTransceiver` layer) and where the same callee is
  called from several places. Passing an error on unchanged (`TRY`, `release_error()`, 4.3) is for the cases where
  the caller adds nothing: a thin wrapper, a helper of the same function, a callee whose message already names
  everything.
- **Passing an error up keeps its code**; context is added with `reword`. `reword(context)` returns an error with the
  same code whose message is the context, then a new line, four spaces and `due to: ` followed by the old message (the
  stored text, without the code name). Every further `reword` puts its context in front again, so the causes read from
  the outermost to the innermost. Rewording an error without a message gives the context alone.
```cpp
auto cookie = bake_cookie(oven);                  // Error{OVEN_TOO_COLD, "My Error"}
if (cookie.is_error())
    return cookie.error().reword(String::from_literal("Could not bake cookie"));
// message() of the returned error:
//   OVEN_TOO_COLD: Could not bake cookie
//       due to: My Error
// after a second reword("Could not serve dessert") further up:
//   OVEN_TOO_COLD: Could not serve dessert
//       due to: Could not bake cookie
//       due to: My Error
```

### 4.3 `ErrorOr<T>`
```cpp
template <typename T> class [[nodiscard]] ErrorOr {
public:
    ErrorOr(T&& value);             // implicit: success, the value is moved into the storage
    ErrorOr(const T& value);        // implicit: success, copy (numbers, spans, small structs)
    ErrorOr(Error&& error);         // implicit: failure
    ErrorOr(ErrorOr&& other);       // takes over value or error; other becomes EMPTY
    ErrorOr(const ErrorOr&) = delete;
    ~ErrorOr();                     // destroys whichever of value or error it holds

    bool is_error() const;          // marks the object as checked
    bool has_value() const;         // marks the object as checked
    const Error& error() const;     // aborts unless HAS_ERROR
    const T& value() const;         // aborts unless HAS_VALUE
    T release_value();              // aborts unless HAS_VALUE; moves the value out; state becomes EMPTY
    Error release_error();          // aborts unless HAS_ERROR; moves the error out; state becomes EMPTY

private:
    alignas(T) alignas(Error) uint8_t m_storage[sizeof(T) > sizeof(Error) ? sizeof(T) : sizeof(Error)];
                                    // value OR error, created with placement new; never both
    uint8_t m_state;                // HAS_VALUE, HAS_ERROR, or EMPTY (released or moved from)
#ifdef MODULE_DEBUG
    mutable bool m_checked;
#endif
};

template <> class [[nodiscard]] ErrorOr<void> {
public:
    ErrorOr();                      // implicit success: `return {};`
    ErrorOr(Error&& error);         // implicit failure
    ErrorOr(ErrorOr&& other);
    ErrorOr(const ErrorOr&) = delete;
    bool is_error() const;
    bool has_value() const;
    const Error& error() const;
    void release_value();           // aborts unless HAS_VALUE; state becomes EMPTY (lets TRY treat both forms alike)
    Error release_error();          // as above
    // the Error in place of the storage above, m_state, m_checked
};
```
- **Value and error share one storage**, so an `ErrorOr<T>` is the larger of `T` and `Error`, plus the state byte.
- `ErrorOr<T>` has no default constructor, so `return {};` compiles only for `ErrorOr<void>`.
- **The result must be checked before anything is read from it.** In debug builds `value()`, `release_value()`,
  `error()` and `release_error()` abort when neither `is_error()` nor `has_value()` was called first, even when the
  value is there (so `f().value()` is always an error), and the destructor aborts when a held value or error was never
  checked. Being lucky is not enough; the check is enforced.
- A returned `ErrorOr` may not be discarded (`[[nodiscard]]`, an error with `-Werror`).
- **Passing an error up unchanged:** `return x.release_error();`. The error moves into the caller's `ErrorOr` (whose
  value type may differ); nothing is copied. `error()` is for reading (its code, its message, `reword`); a copy
  `Error{x.error()}` is not used to pass an error on.
- **`TRY(expression)`** (`base/error_or.h`) does the same in one expression: it evaluates `expression` (an `ErrorOr`),
  returns its error from the enclosing function when there is one, and otherwise hands out the value (nothing for
  `ErrorOr<void>`):
  ```cpp
  #define TRY(expression)                                   \
      __extension__({                                       \
          auto try_result_ = (expression);                  \
          if (try_result_.is_error())                       \
              return try_result_.release_error();           \
          try_result_.release_value();                      \
      })
  ```
  Rules: only in functions that return an `ErrorOr`; **no `TRY` inside the expression of another `TRY`** (the inner
  variable would shadow the outer one, `-Wshadow`); not in test code (tests use `assert_ok`, 9.3). **`TRY` passes the
  error on unchanged, so it is used only where the caller has no context to add** (4.2); where it has, the explicit
  form with `reword` is written instead.

Usage:
```cpp
ErrorOr<void> check_length(int32_t length, int32_t capacity) {
    if (length > capacity)
        return Error{ErrorCode::FRAME_LENGTH_ABOVE_CAPACITY, String::format("length %d above capacity %d", length, capacity)};
    return {};
}

// the caller adds what it knows:
auto checked = check_length(n, capacity);
if (checked.is_error())
    return checked.error().reword(String::from_literal("payload"));

// the caller has nothing to add (a helper of the same function):
const int32_t symbols = TRY(symbol_count(layout));
TRY(check_length(symbols, m_capacity));
```
`String::format` takes C varargs, so a `String` is passed for `%s` as `.chars()`; the `format` attribute makes the
compiler warn when that is forgotten.

### 4.4 Outcomes are not errors: `ErrorOr<Result>`
An outcome that the caller expects and counts ("nothing found", "the CRC failed", "the header is not decodable", "this
burst announces a payload above the capacity") is not an `Error`. It is a **status in the returned value**: the function
returns `ErrorOr<Result>`, a struct with a `status` field next to its data, or `ErrorOr<Status>` when there is no other
data. The `Error` side of the same function stays for failures of the call.
```cpp
struct BurstResult {
    DemodStatus status;                 // what the burst gave
    Header header;                      // also when its CRC failed
    // ... SINR, CFO, codeword flags
    bool succeeded() const { return status_succeeded(status); }
};
ErrorOr<BurstResult> demodulate(Span<const std::complex<float>> y, int64_t y0, const SearchCandidate& candidate);
```
- This holds in particular for **everything received from the air**: any station can transmit broken or hostile data,
  and handling it is normal operation. Outcomes do not allocate.
- *Reasons:* a result with a status keeps its partial data (a header whose CRC failed still reports its fields for the
  statistics, while an `ErrorOr` holds a value or an error, never both); errors become Python exceptions (7.3), outcomes
  are counted; and whether an outcome is "bad" depends on the caller.
- **A status enum** (`enum class DemodStatus : uint8_t`) contains only outcomes of a call that did its job; it never
  repeats an `ErrorCode`. Observations that do not change the outcome (more edges than the result holds) are flags or
  counters in the result.
- **Every status enum has a name function and a success function** next to it, overloads with the same names for all
  status enums, so that tests, tools and the binding treat every status alike:
  ```cpp
  const char* status_name(DemodStatus status);   // "PAYLOAD_DECODED": the enumerator's name, as error_code_name does
  bool status_succeeded(DemodStatus status);     // true when the call produced what it was asked for
  ```
  Both are a `switch` over all values without `default`, so that `-Wall` reports a value that is missing. Which values
  count as success is decided per enum and written at the enum. A result struct with a `status` field also offers
  `bool succeeded() const`.

### 4.5 Errors and threads
`ErrorOr` does not cross threads. A worker thread turns an error into an event for its owner (section 7.2). A message
crosses threads as a clone (`String::clone`, section 5.3) that is moved into the queue; the sending thread keeps no copy
of it. Code-only errors cross as they are.

### 4.6 Programming errors abort
A programming error is not reported to the caller: the program stops with a message, so that a bug cannot be passed
up the call chain or counted as an outcome.
- **`fatal(message)`** (all builds) where continuing would read or write out of bounds: an output span too small, an
  input span shorter than required, a size mismatch that indexing depends on. **`MODULE_ASSERT`** (debug builds) for
  call order and consistency checks that cannot corrupt memory (5.8).
- **Signatures:** a function whose only failures were programming errors returns `T` or `void`, not `ErrorOr`; a
  function that keeps other failures stays `ErrorOr`.
- **Never for anything data from the air can cause: bad input from the air never triggers an abort.** A check becomes an
  abort only when no received data can reach it, also indirectly (a block size computed from a received header length,
  even after its CRC). **A received value reaches a check when it can make the check fail**: when both sides of a
  comparison are computed by the same formula from the same received value, no received value can make them disagree,
  and the check is "impossible by construction"; a bound that holds for every value a received field can carry is the
  same (prove it with a test that runs through all of them). A bound that rests on a margin of estimated values (a
  position from a timing or clock estimate) is reachable: an outcome. The site carries a comment saying why it cannot
  happen ("impossible by construction: ..."); a condition that received data can reach is an outcome (4.4).
- **A check that guards memory comes before the access it guards**, never after a loop that has already written.
- **Conditions on constants alone are `static_assert`s**, not run-time checks: the counts they compare are computed by
  `constexpr` functions (shared ones in a header in the base directory).
- **Input from Python never reaches an abort:** the binding checks it first (7.3).
- Every abort has a test (`assert_aborts` with the expected text of the abort message, section 9.3; tests of a
  `MODULE_ASSERT` carry the tag `debug`).

---

## 5 Base types

All base types live in the base directory, are small, header-mostly, move-only where they own memory, and each has its
own tests.

### 5.1 `Buffer<T>`: owning, allocated once
```cpp
template <typename T> class Buffer {        // T trivially copyable: numbers, complex, plain structs
public:
    static ErrorOr<Buffer<T>> create(ptrdiff_t count);   // zero-filled, aligned (64 bytes)
    Buffer();                                            // empty, no allocation
    Buffer(Buffer&& other);
    ~Buffer();
    T& operator[](ptrdiff_t i);    const T& operator[](ptrdiff_t i) const;   // bounds check in debug builds
    T* data();                     const T* data() const;
    ptrdiff_t size() const;
    Span<T> span();                Span<const T> const_span() const;          // explicit: a view is handed out
    Span<T> slice(ptrdiff_t start, ptrdiff_t count);     // checked in debug builds
    void fill_zero();
};
```
Sizes and indices are `ptrdiff_t` (signed, machine word size). A buffer is never resized. Inner loops may use the raw
pointer from `data()` as a view.

### 5.2 `Span<T>`: non-owning view
A pointer and a length, with `operator[]` (debug-checked), `data()`, `size()`, `slice()`, `is_empty()`, and the implicit
conversion `Span<T>` to `Span<const T>` (2.5). Every function parameter that takes an array is a `Span` (`Span<const T>`
for inputs). A span never outlives what it views.

### 5.3 `String`: immutable, reference counted, NUL-terminated
Used for error messages and for configuration data and reporting; it replaces `std::string`. **It is not used on the
processing path**: fixed-size text there (a callsign in a protocol field) is a fixed byte array. The text lives in a
shared heap block with a reference count, so copies share the text; single-threaded, so the count is not atomic. The
text is always NUL-terminated so that it can be handed to C functions directly.
```cpp
struct StringBlock {             // allocated as one piece: sizeof(StringBlock) + length + 1 bytes
    uint32_t ref_count;
    uint32_t length;             // bytes without the NUL
};                               // the bytes follow the struct: reinterpret_cast<char*>(block + 1)

class String {
public:
    String();                                                    // empty: points at a static "", no block
    static String from_chars(const char* chars, int32_t length);  // copies into a new block
    static String from_c_string(const char* c_string);
    static String format(const char* fmt, ...) __attribute__((format(printf, 1, 2)));   // vsnprintf into a new block
    template <uint32_t N> static String from_literal(const char (&text)[N]);          // no block, no allocation
    String(const String& other);                                 // shares: ref_count + 1 (nothing for static text)
    String(String&& other);
    ~String();                                                   // ref_count - 1, frees the block at 0
    String clone() const;                                        // a new block of its own (static text stays static)
    char operator[](int32_t i) const;                            // debug-checked
    int32_t length() const;
    bool is_empty() const;
    const char* chars() const;                                   // always NUL-terminated
    String substring(int32_t start, int32_t length) const;       // copies into a new block (keeps the NUL rule)
    bool equals(const String& other) const;

private:
    const char* m_chars;           // the bytes behind the block, or the static text
    uint32_t m_length_and_static;  // bits 0-30: length; bit 31: 1 = static text without a block
};
```
- The bytes of a block are located directly behind the `StringBlock` header, computed from the struct's size (no
  flexible array member: it is a compiler extension in C++). The block is found back from the text pointer as
  `reinterpret_cast<StringBlock*>(m_chars) - 1`.
- **Literals without allocation:** a string literal can sit at an odd address, so no bit can be hidden in its pointer;
  the "static, no block" marker is bit 31 of the length. `chars()` needs no branch; only the copy constructor, the
  destructor and `clone` test the bit. `from_literal` accepts arrays only and must only be given string literals or
  other arrays of static storage duration.
- **`clone()`** exists for passing text to another thread: the clone's block is referenced only by the clone, which is
  moved across (section 4.5).
- Out of memory inside `String` aborts with a fixed message (there is no way to report an error about the error).

### 5.4 `Optional<T>`
In-place storage with `emplace(T&& value)`, `clear()`, `has_value()` and `value()` (aborts when empty), for members
that may legitimately be absent. Implemented when the first user needs it.

### 5.5 `Matrix<T>` and `MatrixSpan<T>`: two-dimensional data
Like `Buffer` and `Span`, with two dimensions. Row-major (the order of NumPy's C arrays), with an explicit row stride so
that column windows and sub-matrices are views without copies, and rows can later be padded for SIMD alignment without
changing an interface.
```cpp
template <typename T> class MatrixSpan {           // non-owning view
public:
    MatrixSpan(T* data, ptrdiff_t rows, ptrdiff_t cols, ptrdiff_t row_stride);   // row_stride >= cols
    // implicit conversion MatrixSpan<T> -> MatrixSpan<const T> (2.5)
    ptrdiff_t rows() const;  ptrdiff_t cols() const;  ptrdiff_t row_stride() const;
    T& at(ptrdiff_t r, ptrdiff_t c) const;                         // debug-checked
    Span<T> row(ptrdiff_t r) const;                                // m.row(r)[c]
    MatrixSpan row_block(ptrdiff_t first, ptrdiff_t count) const;
    MatrixSpan col_window(ptrdiff_t first, ptrdiff_t count) const; // keeps the row stride
    MatrixSpan sub(ptrdiff_t r0, ptrdiff_t c0, ptrdiff_t nr, ptrdiff_t nc) const;
    bool is_contiguous() const;                                    // row_stride == cols
    Span<T> as_span() const;                                       // asserts is_contiguous()
    void fill_zero() const;
};

template <typename T> class Matrix {               // owning, allocated once, never resized
public:
    static ErrorOr<Matrix> create(ptrdiff_t rows, ptrdiff_t cols);  // zero-filled, 64-byte aligned
    Matrix(Matrix&& other);  Matrix(const Matrix&) = delete;  ~Matrix();
    ptrdiff_t rows() const;  ptrdiff_t cols() const;
    T& at(ptrdiff_t r, ptrdiff_t c);   Span<T> row(ptrdiff_t r);
    MatrixSpan<T> view();              MatrixSpan<const T> const_view() const;   // explicit, like span()
};
```
- Both access forms are available: `at(r, c)` and `row(r)[c]`.
- A smaller problem uses a `sub` view of a larger matrix (capacity as with `Buffer`). Small matrices that exceed the
  stack guideline live in instance scratch, viewed as a `MatrixSpan`; there is no separate fixed-size matrix type.
- **The matrix types hold shape, views and checked access only. Arithmetic lives in free kernel functions with concrete
  element types** (for example `gram_into(MatrixSpan<const std::complex<float>> f, MatrixSpan<std::complex<double>> a)`),
  each with a scalar reference and SIMD variants (section 8.2). Every operation writes into an output the caller
  provides; there are no expression templates, no temporaries and no operators. An operation is added when at least two
  places need it.
- Two dimensions only. Higher ranks are added when an algorithm needs them, not before.

### 5.6 Pointer types: `OwnPtr<T>`, `NullableOwnPtr<T>`, `NonNull<T>`, `Nullable<T>`
They add type information on top of raw pointers: who owns, and whether null is possible. Two owning types and two
non-owning ones, each pair split by "never null" and "may be null". **All four exist in the base directory from the
start, with their tests, whether or not the library uses them yet** (2.7: no raw pointers):

| | never null | may be null |
|---|---|---|
| owning (unique owner of a heap object) | `OwnPtr<T>` | `NullableOwnPtr<T>` |
| non-owning (a view) | `NonNull<T>` | `Nullable<T>` |

`NonNull` and `Nullable` are still raw pointers underneath, views with the same lifetime caution as `Span`. Each of the
four holds exactly one pointer (`static_assert`).
```cpp
template <typename T> class NonNull {              // never null; non-owning
public:
    NonNull(T& object);                            // implicit: a reference cannot be null
    explicit NonNull(const OwnPtr<T>& owner);      // no check: an OwnPtr is never null; explicit: a view is handed out
    static NonNull from_pointer(T* pointer);       // explicit; aborts on null (all builds)
    NonNull(const NonNull&) = default;             // copies are not checked again
    NonNull& operator=(const NonNull&) = default;
    // implicit NonNull<T> -> NonNull<const T>
    T* operator->() const;
    T& ref() const;
    T* raw() const;                                // for C interfaces only
    bool is_same(NonNull other) const;             // no operator==
};

template <typename T> class Nullable {             // may be null; non-owning
public:
    Nullable();                                    // null
    Nullable(T* pointer);                          // implicit: a raw pointer may be null
    Nullable(NonNull<T> pointer);                  // implicit
    Nullable(const Nullable&) = default;
    Nullable& operator=(const Nullable&) = default;
    bool is_null() const;
    NonNull<T> get() const;                        // aborts when null (all builds)
    T* raw() const;
    void clear();
};

template <typename T> class NullableOwnPtr {       // unique owner of a heap object; may be null
public:
    NullableOwnPtr();                              // null
    NullableOwnPtr(OwnPtr<T>&& owner);             // implicit: takes over the object, gives up the guarantee
    NullableOwnPtr(NullableOwnPtr&& other);        // other becomes null
    NullableOwnPtr(const NullableOwnPtr&) = delete;
    NullableOwnPtr& operator=(const NullableOwnPtr&) = delete;
    NullableOwnPtr& operator=(NullableOwnPtr&&) = delete;
    ~NullableOwnPtr();                             // destroys and frees the object, if any
    bool is_null() const;
    NonNull<T> get() const;                        // aborts when null (all builds)
    void set(OwnPtr<T>&& owner);                   // destroys the current object, if any, and takes over owner's
    OwnPtr<T> take();                              // hands the object to an OwnPtr; aborts when null; becomes null
    void clear();                                  // destroy now; becomes null
private:
    T* m_pointer;
};

template <typename T> class OwnPtr {               // unique owner of a heap object; never null
public:
    static ErrorOr<OwnPtr> create_from(T&& value); // the one allocation: moves the value to the heap
    OwnPtr(OwnPtr&& other);                        // other is left empty and may only be destroyed
    OwnPtr(const OwnPtr&) = delete;
    OwnPtr& operator=(const OwnPtr&) = delete;
    OwnPtr& operator=(OwnPtr&&) = delete;
    ~OwnPtr();                                     // destroys and frees the object
    T* operator->() const;                         // no check needed by the caller
    T& ref() const;
private:
    NullableOwnPtr<T> m_inner;                     // the implementation: OwnPtr wraps NullableOwnPtr
};
```
- **`OwnPtr` is never null.** It has no default constructor, no `is_null()` and no `clear()`; it comes only from
  `create_from` or `take()`, so its users need no check (`operator->`, `ref()`, `NonNull<T>(own_ptr)`). The one empty
  state C++ cannot rule out is "moved from": such an `OwnPtr` may only be destroyed, and debug builds assert this
  (`MODULE_ASSERT` in `operator->` and `ref()`).
- **`NullableOwnPtr`** is the owning pointer that may be absent (an optional part, a slot filled later); it is filled
  with `set` or by moving an `OwnPtr` into it, and `take()` turns it back into an `OwnPtr`.
- **The nullable types have no `operator->`**, so that every access to their object passes a visible null check: a
  user either calls `get()` at each use, or takes the `NonNull` once into a block-local variable and works on that:
  ```cpp
  if (!trace.is_null()) {                                   // Nullable<const HeaderTrace> trace
      const NonNull<const HeaderTrace> t = trace.get();      // checked once
      copy_into(t->llr, llr);
      copy_into(t->quantised, quantised);
  }
  ```
- **No duplicated code:** `NullableOwnPtr` holds the pointer and does the freeing; `OwnPtr` wraps one and only takes
  away the null state. The two are friends of each other for `set`, `take` and the converting constructor;
  `NonNull(const OwnPtr&)` needs no access beyond `ref()`.
- **When to use them:** parameters stay references (`T&`, `const T&`). Stored non-owning pointers (members, queue
  entries) are `NonNull` or `Nullable`. `OwnPtr` where an object must have a **stable address** (other subsystems or
  threads keep pointers to it, so it must not move with its owner); `NullableOwnPtr` where it is also optional. Raw
  `T*` only in the exceptions of 2.7.
- The owning types hold **movable types only** (`create_from` moves an already created object onto the heap, which fits
  the `static create` pattern). There is no `release()` and no variadic "construct in place".
- `OwnPtr::create_from` allocates: set-up only. Moving an `OwnPtr` or a `NullableOwnPtr` is allowed everywhere (3.1).
- No `[]` on the pointer types: arrays are `Span`, `Buffer`, `Matrix`.

### 5.7 `FuncPointer<Signature>`
```cpp
template <typename Signature> using FuncPointer = Signature*;   // FuncPointer<uint64_t()> clock;
```
Function pointers are allowed for injecting a dependency into a component (a clock, a callback set at configuration).
They are not used to rebuild virtual dispatch (no tables of function pointers, no webs of callbacks).

### 5.8 Checks
`MODULE_ASSERT(condition, "message")` in debug builds (prints file, line and message, then aborts; in release builds the
condition is not evaluated, so it must be free of side effects) and a `fatal(message)` function in all builds, used by
the base types when something that is not there is accessed.

### 5.9 Memory layout at I/O boundaries
Data that crosses an I/O boundary (sample streams to and from devices and Python, protocol bytes) has an explicitly
specified layout: a struct of fixed-width fields with a `static_assert` on its size, or a byte array with explicit
packing. Internal standard-library types are relied on only where the standard guarantees their layout
(`std::complex<float>` is an array of two `float`, real part first).

### 5.10 `SeqlockCell<T>`: one value, one writer, readers without a lock
For a small plain-data value that one thread publishes and other threads read as a whole (the operating state of the
`BurstTransceiver`, 7.2). Header `base/seqlock_cell.h`.
```cpp
template <typename T> class SeqlockCell {   // static_assert: T trivially copyable, 64-bit atomics lock-free
public:
    struct Snapshot {
        T value;
        uint64_t generation;                // 0 for the initial value, then 1, 2, ... per publish
    };
    explicit SeqlockCell(const T& initial);
    SeqlockCell(const SeqlockCell&) = delete;
    uint64_t publish(const T& value);       // the ONE writer; never waits; returns the new generation
    Snapshot read() const;                  // any reader; always a whole value, never a mix of two
private:
    std::atomic<uint64_t> m_seq;            // odd while a publish is in progress
    std::atomic<uint64_t> m_words[(sizeof(T) + 7) / 8];   // the value, word by word
};
```
- **The value type stays plain.** `T` has ordinary fields; the atomics are inside the cell only. `publish` makes the
  sequence number odd (an acquire-release read-modify-write), stores the value word by word (release stores) and makes
  the number even again (release). `read` loads the number (acquire), the words (acquire) and the number again; it
  retries while a publish is in progress or happened during the copy, then copies the words into a `T`.
- **No data race and no fences:** every concurrent access is an atomic access, so the TSan build checks the cell.
  GCC's TSan does not support explicit memory fences, so the cell does not use them.
- **One writer only.** The cell cannot check it; its owner documents who the writer is (in the `BurstTransceiver`, the
  binding, serialised by its busy flag). A second writer is a programming error.
- **Small values, rare writes.** A reader copies the whole value each time it takes it and retries only while a publish
  runs. Many records travel through a ring (7.2), not through a cell.
- Tests: a reader thread never sees a torn value while a writer publishes in a loop (TSan build); the generation counts
  the publishes.

### 5.11 Closed integer types: `Id`, `SampleIndex`, `SampleCount`
An integer that may only be compared or combined with its own kind gets a closed type, so that the compiler rejects a
hash compared with a sequence number, or a position of one sample clock compared with a position of the other. Header
`base/closed_types.h`. Each type is exactly as large as its representation (`static_assert`) and costs nothing at run
time.
```cpp
template <typename Tag, typename Rep> class Id {      // an identity: equal or not, nothing else
public:
    constexpr Id();                                   // zero
    constexpr explicit Id(Rep value);
    constexpr Rep value() const;                      // the plain integer, at a boundary only
};                                                    // ==, != (hidden friends)

template <typename Clock> class SampleCount {         // a number of samples of one clock (a distance, a duration)
public:
    constexpr SampleCount();                          // zero
    constexpr explicit SampleCount(int64_t count);
    constexpr int64_t count() const;
};                                                    // count + count, count - count; ==, !=, <, <=, >, >=

template <typename Clock> class SampleIndex {         // a position in the stream of one clock
public:
    constexpr SampleIndex();                          // zero
    constexpr explicit SampleIndex(int64_t index);
    constexpr int64_t index() const;
};                                                    // index + count, index - count -> index; index - index -> count;
                                                      // ==, !=, <, <=, >, >=
```
- **The project's closed types** are aliases with a tag (an empty struct that is only declared, never defined):
  `AddressHash = Id<AddressHashTag, uint16_t>`, `SsidCode = Id<SsidCodeTag, uint8_t>`; `DeviceSample` and
  `DeviceSampleCount` (`SampleIndex` / `SampleCount` of `DeviceClock`, the I/O counter at 150 / 192 kS/s);
  `CoreSample` and `CoreSampleCount` (of `CoreClock`, the RX chain at 226.4 kS/s). The tags and these aliases are
  declared in `forward.h` (6.1).
- **Construction is explicit** (`DeviceSample(t)`; `DeviceSample d = 5;` does not compile). The **zero default** lets
  plain-data structs that hold them be value-initialised.
- **What does not compile** is the point of the types: a position of one clock against a position of the other; an
  `AddressHash` against a `uint16_t` or another `Id`; position + position; an order on an `Id`.
- **From one clock to the other only through a function that knows the rate ratio** (the rate adapter's), never by
  taking `.index()` out and wrapping it again. Taking the plain value out is for boundaries: packing a frame, a C
  interface, a log line, the binding (Python receives plain integers).
- **The operators** are hidden friends of the templates (2.5); they are the only operators on integer-like types we
  define.
- A closed type is introduced where its values are used, not ahead of them; the list above grows with the code.

---

## 6 Naming and layout
- Functions, methods, variables, members, namespaces and files: `snake_case`. Types and classes: `PascalCase`.
  Constants: `UPPER_SNAKE_CASE`. Where the module ports Python code, names are taken from the Python counterparts, so
  that the two can be read side by side.
- Private members of classes are prefixed `m_`. Structs have no prefix.
- Files: `name.h` and `name.cpp`, tests in `name.test.cpp` next to them; include guards.
- Every ported function carries a one-line comment naming the Python function it replaces.
- The code layout (one directory per area) is a starting point; a larger subsystem may get its own directory.

### 6.1 Includes and `forward.h`
The goal is to pull in as little code as possible through includes.
- **`src/forward.h`** declares every class, struct and `enum class` of the library (at namespace scope), **in
  alphabetical order, case-insensitive**, in namespace `modem`: templates with their parameter list (`template <typename T> class
  Span;`), enums with their underlying type (`enum class DemodStatus : uint8_t;`). After the list, in a block of their
  own and also alphabetical, come the **tags and aliases of the closed integer types** (5.11: `struct AddressHashTag;`,
  `using AddressHash = Id<AddressHashTag, uint16_t>;`), because their whole definition is a declaration. It contains
  nothing else. Other type aliases and nested types are not listed.
- **A header includes the full header of a type only where it needs the complete type** (a member or value of that
  type, a call into it, its size, an inline function body that uses it). Where the name is enough (a
  reference or pointer-type parameter or return, a `NonNull<T>` / `Nullable<T>` member, a declaration of a function
  that takes or returns the type), it includes `forward.h`. Source files include what they use.
- **An `enum class` keeps its full header** wherever one of its values is named or a member or value of its type is
  declared (its users name its values), although its declaration in `forward.h` would compile.
- **No other file forward-declares a library type**; it includes `forward.h`.
- **Third-party types** (for example PFFFT's `PFFFT_Setup`) are not in `forward.h`: they are forward-declared, if at
  all, in the one header that wraps the library.
- Tools and tests may include `forward.h`; their own types are not listed in it.
- **A scan keeps it complete:** a test checks that every library type is listed, that the list is alphabetical and
  matches each type's kind (`class` / `struct`, enum underlying type, template parameters), and that no other file
  forward-declares a library type.

---

## 7 Instances, threads and the Python interface

The module has two layers.

### 7.1 The DSP layer
- The processing is done by **DSP instances** (a receiver, a transmitter and their parts). A DSP instance **owns no
  thread and takes no lock**; at any time one thread calls it. It does data processing only, no I/O and no thread
  management.
- **Instances share nothing mutable.** Their object graphs are separate; only compile-time constant tables may be shared
  read-only (3.4), and the resources of the C library and the operating system (for example `stderr`).
- An instance allocates everything at creation (section 3) and is destroyed as a whole.

### 7.2 The `BurstTransceiver` layer
- The **`BurstTransceiver` class** is the real-time part of the station: it transmits and receives bursts and carries
  out their exchanges on the air (porting guide 7). It owns the DSP instances, the queues and rings between them, the
  worker threads, and the module's overall state (operating state and mode, data to transmit and received, the
  interface to Python). It hides all of this from Python. The DSP instances do the processing for it.
- **Naming:** "transceiver" alone always means the RF hardware (the SX1255, a radio, the simulated front end of a loop
  test); the class is always called `BurstTransceiver`, never shortened. The chip transceives a continuous sample
  stream, the class transceives bursts. "The `BurstTransceiver` layer" is the class with its subsystem classes. Until
  2026-12-12 the class was called `Modem`; the modem as a whole is the C++ module together with the Python application.
- **No god class:** cohesive parts are separate subsystem classes that the `BurstTransceiver` composes (for example a
  sample I/O path, an RX worker, a TX worker, an event queue, the state machine). DSP instances that threads or other
  subsystems point to are held in `OwnPtr` for stable addresses.
- Rules of this layer:
  - samples move through **bounded, lock-free single-producer/single-consumer rings**; no allocation in the real-time
    threads (the processing-path rule applies there);
  - **errors in worker threads become events** for the owner (4.5);
  - **no calls from C++ threads into Python**: Python polls or waits for events, with the GIL released while waiting;
  - a **defined shutdown order**;
  - thread placement (cores) and scheduling (class, priority) are **configuration** passed in from Python; when the
    operating system refuses them, that is a reported error, not a silent fallback;
  - a **threadless step mode** is required: the caller pushes samples and drives the stages itself, deterministic and
    without real time, for tests and for emulators that run several modems in one process;
  - **operating state is set by calls:** values the application changes while the modem runs (for example the station's
    own callsigns or a timing setting of the link) are operating state of the `BurstTransceiver`, changed through its
    methods. A thread takes over a new value at a defined point of its work (for example when it starts on the next
    burst), so that one unit of work sees one consistent set, and without a lock in the real-time threads (a value
    published through a `SeqlockCell`, 5.10, or a message in a bounded queue). Sizes, capacities, rates and the thread
    placement are configuration (7.3);
  - **subsystems are coupled through the layer's bounded queues and rings**, never through callbacks: a stage writes
    its results into the queue that the next stage reads (the decode queue, the ACK queues, the event rings), and a
    bench or a test reads the same queues. No result sinks of function pointers (5.7);
  - **a subsystem with several back ends** (a hardware back end, a recording one for tests, none) is one class with a
    closed `enum class` of back ends and a `switch` where they differ, as the SIMD kernel selection; no interface
    classes (2.2) and no tables of function pointers (5.7). A recording back end logs what it would have done, so that
    tests check the sequence;
  - **time inside the layer is a closed type** (5.11): device sample positions and counts as `DeviceSample` /
    `DeviceSampleCount`, the RX chain's as `CoreSample` / `CoreSampleCount`.
- The threads are POSIX threads (`pthread`, needed for pinning and priority); *proposal, to be confirmed with the first
  implementation*. `<atomic>` is allowed (2.3).

### 7.3 The binding
- The binding uses the **raw CPython C API**, no binding library (few dependencies, section 8).
- It exposes **a Python type that wraps one `BurstTransceiver`** (and, for tests, the DSP instances it exposes). Its
  methods are the processing, queueing and query calls; destroying the Python object destroys the C++ object. Changing
  the configuration (sizes, capacities, rates, thread placement) means creating a new object; operating state is set
  through methods (7.2).
- Inputs arrive through the buffer protocol; outputs are **copied** into new Python objects, so Python owns what it
  receives.
- **Python sees no internal structure.** Events reach Python through **one** poll call (all pending events, in the
  order of their device sample index) and **one** wait call (blocks with the GIL released until an event is pending or
  a time-out passes). How many rings the layer has, which classes of events it keeps and how it merges them stays
  inside the binding. Time stamps reach Python as plain integers (device sample positions); Python converts them for
  logs and statistics.
- Errors from `ErrorOr` become Python exceptions in the binding layer (`ValueError`, `RuntimeError`) with the message
  text and the code. This is the only place where errors turn into exceptions. Statuses reach Python in the returned
  value, with their names (`status_name`).
- **Everything that comes from Python is checked before the C++ is called**: sizes, shapes, value ranges and the call
  order (for example a call on a modem that is not running). A violation raises a Python exception. Python code can
  never reach an abort of the module (4.6), which would end the interpreter.
- The binding releases the GIL around long computations and waits, so that other Python threads keep running and
  different instances may be used from different threads at the same time. **One instance refuses a second concurrent
  synchronous call** (a busy flag per instance).

---

## 8 Dependencies and SIMD

### 8.1 Dependencies
- As few as possible, to limit the complexity of the code and of the build.
- Where reinventing the wheel would lead astray, the implementation is based on industry-standard libraries (for
  example an FFT). They are vendored in the source tree with their licence files.

### 8.2 SIMD kernels
SIMD code of our own is allowed, **only in the form of swappable kernels**: one algorithm step with one interface and
several implementations that can be exchanged and compared.
- **The scalar implementation is the specification** and the test reference of the kernel.
- Variants: **`neon`** (ARM NEON intrinsics from `<arm_neon.h>`) and **`vext`** (GCC vector extensions: vector types
  declared with `__attribute__((vector_size(N)))` and ordinary operators on them; GCC only, a named exception to 2.1).
  No inline assembly.
- The variant is chosen at build time by one option with the values **`scalar`**, `vext`, `neon`; a test fails when a
  build silently falls back to a different variant than the one requested.
- SIMD code exists only inside kernels; the code around them is plain C++.
- **Two kinds of tests for every kernel** (section 9.2).
- **Threading inside an instance is an optimisation**, to be added carefully and informed by measurements; threads live
  in the `BurstTransceiver` layer (7.2).

---

## 9 Build and tests

### 9.1 Build
- The build is **as simple as possible** and the build script is **written in Python** (the project's authors know Python
  better than shell): a plain script that calls the compilers. **No CMake**, no other build-system generator, no build
  framework.
- Our code builds with the strict flags (2.1); test code builds with exceptions enabled (9.3).
- The C++ unit tests run under the sanitizers. Tests from Python use the normal (uninstrumented) build, because a
  sanitizer build cannot simply be loaded into an uninstrumented Python interpreter.

### 9.2 Kernel tests
1. **Behaviour tests**: the same tests (expected outputs, error paths, edge cases) run against every variant built.
2. **Comparison tests**: every variant against the scalar reference on generated inputs, covering cases the behaviour
   tests do not reach. **Integer kernels: bit-identical. Float kernels: within a stated tolerance** (fused
   multiply-adds and a different order of summation across lanes change the last bits); the tolerance is stated in the
   test.

### 9.3 The test framework
All C++ tests use one small test framework, part of the project's test utilities. Test functions are not called by hand:
they are declared as objects and run by a runner.

**Rules for test code** (wider than the module's rules):
- Test code may use the standard library freely (`std::function`, `std::vector`, `std::unordered_map`, `std::string`,
  iostreams), exceptions and lambdas; it introduces no third-party dependency.
- The allocation rules do not apply to test code.
- Library code never includes test headers.

**Declaring tests:**
```cpp
static TestSuite crc_suite("Crc", [](Tester& it) {
    it.before_each([](const Test& test) { /* ... */ });
    it("check values of the frame definition", [] {
        assert_equals("CRC-16 of 123456789", CRC16_CHECK, crc16_ccitt(text_span("123456789")));
    });
    it("every single bit flip is detected", [] {
        auto cw = assert_ok("buffer", Buffer<uint8_t>::create(24));
        // ...
        expect_true("flip of bit " + std::to_string(bit) + " detected", !still_ok);
    });
    it("an index out of range aborts", [] {
        assert_aborts("cw[24] of 24 bytes", "index out of range", [] { /* ... */ });
    }).tag("debug");
});

int main(int argc, char** argv) {
#ifdef MODULE_DEBUG
    return run_tests(argc, argv);
#else
    return run_tests(argc, argv, {"debug"});   // tests that need the debug checks are skipped, not left out
#endif
}
```
- A **`TestSuite`** is a global object with a name. Its constructor calls the suite lambda with a **`Tester`**; the suite
  registers itself in a registry that is built on first use (a function-local static, so the order of static
  initialisation does not matter).
- **`it(name, body)`** declares one test and returns it. The suite lambda only *declares*: it calls `it`, `tag` and the
  hook setters and nothing that can fail or that calls into the library (it runs during static initialisation, before
  `main`).
- **The name of a test is a sentence that states the behaviour it checks** ("a negative size is the error
  SIZE_OUT_OF_RANGE"), not a function name.
- **Test bodies are lambdas inside `it`**, also long ones; there is no length limit. Helper code that several tests
  share is factored out into functions (in the file's anonymous namespace, or in the common test utilities).
- **Tags:** `Test::tag(name)` adds a tag and returns the test, so tags chain: `it("...", [] {...}).tag("debug")`. Most
  tests have none. A tag is a short lowercase word; it never equals a suite name. **A test that compiles in a build is
  registered in that build.** A test that cannot work in a build (for example one that needs `MODULE_DEBUG`) is tagged,
  and the build's `main` skips the tag with `run_tests(argc, argv, {"tag"})`. `#ifdef` around a test only when it does
  not compile (tests that call NEON intrinsics outside NEON builds). So the builds of one **build family** (the same
  SIMD variant and the same stage-timing setting) count the same tests.
- **Hooks:** `before`, `after` (once per suite, only when at least one of its tests runs), `before_each`, `after_each`
  (taking `const Test&`). They may be set anywhere in the suite lambda and apply to all tests of the suite. `after` and
  `after_each` run also when a test failed; a failing `before` fails every test of the suite.
- **Locations without macros:** `it` and every check take a defaulted last parameter
  `TestLocation loc = TestLocation::here()`, where `here()` uses `__builtin_FILE()` and `__builtin_LINE()` as default
  arguments (GCC and Clang; the C++17 equivalent of `std::source_location`). Each failure reports the line of the check
  that failed. A `Test` knows its own location. `TestLocation::to_string()` formats a location as `filepath:linenum`,
  the form compilers and editors understand; every location in the output is written that way.

**Checks**, JUnit-style: **a required description first, then expected, then actual**, the location implicit:
```cpp
template <typename E, typename A>
void assert_equals(const std::string& message, const E& expected, const A& actual, TestLocation loc = TestLocation::here());
```
- `assert_*` records the failure and ends the test (it throws a plain `TestFailure { message, location }`, which the
  runner catches). `expect_*` records the failure and continues; the test fails at its end.
- **`expect_*` by default; `assert_*` where later checks depend on the result** (a size checked before indexing, a
  value created or parsed before it is used).
- **Expected and actual are passed in the right order, always**: *expected* is the value the test knows in advance (a
  literal, a reference value, a vector file, an independent computation), *actual* is the value the code under test
  produced. The failure message names them that way; swapped arguments make it wrong.
- **The description says what is checked**: the expression text is enough when the expression says it
  (`"q.waiting()"`); where the expected value is a bare number or the check is an invariant, the description states the
  intent ("sum of the stage times equals the call time").
- **Integers of different types and signedness are compared by value** (`assert_equals("size", 100, b.size())`
  compares an `int` with a `ptrdiff_t` correctly, `-1` never equals an unsigned value): no casts. Floating-point values
  are compared with `_near`.
- Every check is counted; the runner reports the checks per test and in total.
- The set: `assert_/expect_true`, `assert_/expect_equals`, `assert_/expect_near` (absolute or relative tolerance),
  `assert_/expect_spans_equal` and `assert_/expect_spans_near` (report the number of mismatches and the first one, with
  its index and both values; the tolerance of `..._near` may be relative to the RMS), `assert_/expect_bits_equal` (byte
  comparison, for bit identity), `assert_/expect_error(message, ErrorCode, result)`, `assert_/expect_no_error(message,
  result)` (`assert_no_error` for `ErrorOr<void>`, which has no value for `assert_ok`), `assert_aborts(message,
  [expected_text,] body)`, `fail(message)`.
- **`assert_ok(message, result)`** unwraps an `ErrorOr` or ends the test with the error's message. Unwrapping is always
  hard: when there is an error there is no value to continue with.
- Every failure message contains the description, the expected and the actual value (both can be computed).
- **Where failures are recorded:** the runner keeps a process-wide "current test" record (with a mutex, so that worker
  threads of `BurstTransceiver` tests can use `expect_*`). Checks in `before`/`after` count towards the suite. A check
  with no test running aborts with a clear message.

**Running:**
- One test program per build variant (`scalar`, `vext`, `neon`, sanitizer builds), linked from all test object files.
- Command line: `--list` (every selected test with its tags; a test that a tag skips is listed and marked as skipped),
  `--suite S`, `--test S/name`, `--only TAG`, `--skip S`, `--skip S/name` or `--skip TAG` (all repeatable),
  `--isolate`; options for the tests themselves are written `--data-NAME=VALUE` and read
  inside a test as `test_option("NAME")` (empty when not given). Any other option, and a suite, test or tag that does
  not exist, is an error at start-up.
- Selection: a test runs when `--suite` / `--test` select it (all tests when neither is given), it has one of the
  `--only` tags (when any is given), and neither `--skip` nor a tag skipped by the program leaves it out.
- Output: one `PASS`/`FAIL` line per test (failures with `filepath:linenum` and message), a `SKIP` line for a selected
  test that a tag leaves out, a summary at the end; **passed + failed + skipped is the number of tests registered in the
  program, whatever the selection**, and the same for all builds of one family. Exit code 0 when everything passed, 1
  otherwise (also when no test ran). A failing test never stops the run.
- **`assert_aborts(message, expected_text, body)`** runs `body` in a child process of its own, keeps the child's error
  output, and passes when the child ends with SIGABRT **and** its error output contains `expected_text` (a part of the
  `fatal` or `MODULE_ASSERT` message), so that the test proves which check fired and not merely that something aborted
  (a debug build's own `Span` check can abort first). Abort tests of the library always name the text;
  `assert_aborts(message, body)` without it remains for tests of the framework and of `fatal` itself. It works with
  and without `--isolate`.
- **`--isolate`** runs each test in a child process (`fork`): a test that aborts (an assertion of the module, `fatal`, an
  unchecked `ErrorOr`) is reported as failed with its signal and the run goes on; the child sends its record to the
  runner through a pipe.
- Full names are `Suite/test`; a duplicate suite name or full name is an error at start-up.
- **Data-driven suites:** tests are registered during static initialisation, before the command line is read, so a
  suite that registers one test per data file reads a fixed directory (relative to the repository root); `--data-...`
  options are for values that a test reads while it runs.

**Traps** (rules):
- **Test object files are linked directly, not through a static archive** (the linker drops registration objects that
  nothing references, and the tests silently disappear), or with `--whole-archive`.
- **Local variables of the suite lambda end when it returns**; a test must not capture them by reference. State shared by
  a suite lives at file scope (an anonymous namespace), is created in `before` and released in `after`.
- **No throwing check inside a callback that library code calls** (the library is built without exceptions; unwinding
  through it ends the program). Inside such callbacks use `expect_*`, or record and check after the call returns.
  `assert_*` only in the test's own thread.
- Tests do not depend on the order of tests or on state left by another test (`--isolate` is the strict check).

---

## 10 Comments
Unintuitive implementation details always carry a comment (2.7). Every ported function names the Python function it
replaces (6). Lifetime rules of returned views are stated where the view is declared (2.9).

---

## 11 Cases the guide does not cover
Decide them in the same spirit, and record the decision where the project keeps its porting notes:
- performance first;
- no allocation on the processing path (allowed during initialisation, configuration, and helper functionality such as
  error reporting);
- minimal reliance on the standard library;
- no exceptions outside test code;
- minimal or no templates;
- no virtual methods and no inheritance: object orientation by composition.

---

## 12 Changes

### 12.1 From version 3.7 (2026-12-12) to version 3.8 (2026-12-17)
| Section | Change |
|---|---|
| 2.3 | `ptrdiff_t` / `size_t` only for sizes of and indices into objects in memory and at C interfaces; `<atomic>` allowed |
| 2.1, 2.6 | The GNU statement expression of `TRY` as a named extension; `TRY` approved, the local `TRY_ASSIGN` / `DEMOD_TRY` macros removed |
| 4.2 | Context is added with `reword` wherever the caller knows something the callee's message does not say; passing an error on unchanged only where the caller adds nothing |
| 4.3 | `release_error()` on `ErrorOr<T>` and `ErrorOr<void>` (and `void release_value()` on `ErrorOr<void>`): an error is passed up with `return x.release_error();` or `TRY`, not as a copy `Error{x.error()}`; the `TRY` macro and its rules |
| 2.4 | Templates: `SeqlockCell`, `Id`, `SampleIndex`, `SampleCount` |
| 2.5 | Operators: those of the closed integer types; `==` / `!=` on small value structs (for example `Callsign`) |
| 2.8 | Every integer has a stated width; no machine-width types or functions that return them (`lround`); closed types for values that may only meet their own kind |
| 5.10 | New: `SeqlockCell<T>` |
| 5.11 | New: the closed integer types `Id`, `SampleIndex`, `SampleCount` and the project's aliases |
| 6.1 | `forward.h` also declares the tags and aliases of the closed integer types |
| 7.2 | Operating state through a `SeqlockCell`; subsystems coupled through queues, not callbacks; several back ends as one class with an enum; time as closed types; `<atomic>` allowed, `pthread` still a proposal |
| 7.3 | Python sees one poll and one wait call for events and plain integers for time stamps |

### 12.2 From version 3.6 to version 3.7 (both 2026-12-12)
| Section | Change |
|---|---|
| 7.2, 7.3, 8.2, 9.3 | The `Modem` class and layer are renamed `BurstTransceiver`; 7.2 defines it as the real-time part of the station and adds the naming rule ("transceiver" alone is the RF hardware; the class name is never shortened) |

### 12.3 From version 3.5 (2026-12-09) to version 3.6 (2026-12-12)
| Section | Change |
|---|---|
| 7.2 | New: operating state is set by calls; threads take a new value over at a defined point, without locks in the real-time threads |
| 7.3 | "Reconfiguring means creating a new object" narrowed to the configuration (sizes, capacities, rates, placement); operating state through methods |

### 12.4 From version 3.4 (2026-12-08) to version 3.5 (2026-12-09)
| Section | Change |
|---|---|
| 6.1 | `forward.h` in case-insensitive alphabetical order; an `enum class` keeps its full header where its values are named or a member or value of its type is declared |

### 12.5 From version 3.3 (2026-12-06) to version 3.4 (2026-12-08)
| Section | Change |
|---|---|
| 2.5, 5.6 | `Nullable` and `NullableOwnPtr` have no `operator->`: `get()` at each use or a block-local `NonNull` |
| 6.1 | New: `src/forward.h` declares every library type in alphabetical order; headers include it wherever the name is enough; no other forward declarations of library types; a completeness scan |

### 12.6 From version 3.2 (2026-12-05) to version 3.3 (2026-12-06)
| Section | Change |
|---|---|
| 2.7 | No raw pointers; a closed list of exceptions (C interfaces, inside the base types, inner-loop and kernel locals from `data()`, `const char*` static text, `FuncPointer`) |
| 2.7 | References only as function parameters and return types; no reference locals, members or range-for variables (test code exempt) |
| 4.6 | Bad input from the air never triggers an abort; when a received value "reaches" a check (it can make it fail; same formula on both sides is impossible by construction; margins of estimates are reachable); guards before the access; conditions on constants as `static_assert` |
| 5.6 | All four pointer types exist from the start, with or without a user |
| 9.3 | `assert_aborts(message, expected_text, body)`: the abort message must contain the expected text |

### 12.7 From version 3.1 to version 3.2 (both 2026-12-05)
| Section | Change |
|---|---|
| 4 | Three kinds of things that go wrong (failure, outcome, programming error), each with one way of being reported; a function that can only meet programming errors returns `T` / `void` |
| 4.4 | Outcomes as a status in the returned value (`ErrorOr<Result>`, `ErrorOr<Status>`); every status enum has `status_name` and `status_succeeded`, result structs `succeeded()` |
| 4.6 | New: programming errors abort (`fatal` against out-of-bounds access, `MODULE_ASSERT` for call order and consistency); never for conditions data from the air can reach; every abort tested |
| 7.3 | The binding checks everything from Python before calling the C++; statuses reach Python with their names |
| 9.3 | Equal test counts per build family; `--list` lists tests skipped by a tag, marked as skipped |

### 12.8 From version 3 (2026-11-26) to version 3.1
| Section | Change |
|---|---|
| 2.6 | `TRY_ASSIGN` / `DEMOD_TRY` approved for now |
| 4.1 | `TEST_`-prefixed error codes for the test utilities |
| 4.2, 4.3 | `reword(context)` puts the context in front of the old message ("due to:" lines); the code name is added only by `message()` |
| 9.3 | Tags (`it(...)` returns the test, `Test::tag`, `--only`, `--skip TAG`, tags skipped by the program); a test that compiles is registered in every build; passed + failed + skipped is constant |
| 9.3 | Test names are sentences; test bodies are lambdas without a length limit, shared helpers are functions; `expect_*` by default, `assert_*` where later checks depend on it; expected and actual always in the right order; descriptions; integers compared by value without casts |
| 9.3 | `assert_aborts` works without `--isolate`; `assert_no_error`; data-driven suites read a fixed directory |

### 12.9 From version 2 (2026-11-03) to version 3
| Section | Change |
|---|---|
| 2.1 | Named exceptions to "no compiler extensions": vector extensions in SIMD kernels, builtins in the test framework; third-party code built as its vendor documents it |
| 2.2, 9.3 | Lambdas, exceptions and the standard library allowed in test code |
| 2.4 | Template exception extended to the new base types |
| 2.5 | New: `operator->` on the pointer types; implicit conversions only towards cheaper and safer views; handing out views always explicit |
| 2.6 | New: macros only with a named approval; `STAGE_BEGIN`/`STAGE_END` approved |
| 2.7 | Raw pointers only at C interfaces; comments required for unintuitive details |
| 2.9 | New: structs as open data with methods, classes as abstractions; views of a class's internals decided case by case |
| 3.1 | Moving is always allowed; ownership may be handed over by moving |
| 3.4 | New: fixed tables built once in `create()` or at compile time, never lazily; size-dependent tables in scratch |
| 3.5 | Stack guideline of about 512 bytes |
| 4 | `Error` carries a required, generated `ErrorCode` and an optional message, `reword` keeps the code; `ErrorOr` keeps value and error in one storage and must be checked before any access; expected outcomes are status codes; errors across threads |
| 5.3 | `String::clone()`; `String` not used on the processing path |
| 5.4 | `Optional` kept as a specification, implemented when needed |
| 5.5 | New: `Matrix` / `MatrixSpan`, arithmetic in free kernels |
| 5.6, 5.7 | New: `OwnPtr`, `NullableOwnPtr`, `NonNull`, `Nullable`, `FuncPointer` |
| 5.9 | New: explicit memory layout at I/O boundaries |
| 6 | Layout may grow by subsystem |
| 7 | Two layers: DSP instances without threads, the `Modem` layer with subsystems, threads and the Python side; threadless step mode |
| 8.2 | "No SIMD code of our own" replaced by swappable SIMD kernels (`scalar` reference, `neon`, `vext`) |
| 9.1 | Build script in Python |
| 9.2 | Two kinds of kernel tests |
| 9.3 | New: the test framework |
| 10, 11 | New short section on comments; the former section 10 ("cases the guide does not cover") is now 11 |
