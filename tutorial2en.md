# LOOM Programming Language Tutorial (v1.26.12)

LOOM is a compiled, statically typed systems programming language featuring an assembly-like syntax and direct x86-64 code generation without LLVM dependencies.

## Table of Contents

1. [First Program](#1-first-program)
2. [Variables and Types](#2-variables-and-types)
3. [Arithmetic and Operators](#3-arithmetic-and-operators)
4. [Conditionals](#4-conditionals)
5. [Loops](#5-loops)
6. [Functions](#6-functions)
7. [Pointers](#7-pointers)
8. [Structs](#8-structs)
9. [Arrays](#9-arrays)
10. [Dynamic Memory](#10-dynamic-memory)
11. [Constants and Enumerations](#11-constants-and-enumerations)
12. [Modules and Standard Library](#12-modules-and-standard-library)
13. [What's Next](#13-whats-next)

---

## 1. First Program

Execution starts inside the `main` module:

```loom
module main

import console

fn main() -> i64 {
    console.println("Hello, LOOM 1.26.12!")
    ret 0
}
```

## 2. Variables and Types

LOOM enforces explicit static typing across primitive types (`i8`-`i64`, `u8`-`u64`, `f32`, `f64`, `bool`, `ptr<T>`, `void`). Globals use `let`, casts use `as`, and sizes use `sizeof(T)`.

## 3. Arithmetic and Operators

Supports standard arithmetic (`+`, `-`, `*`, `/`, `%`), bitwise operators, short-circuit logical operators (`&&`, `||`, `!`), and comparisons.

## 4. Conditionals

Branching is handled via `if` and `else` blocks without mandatory parentheses around conditions.

## 5. Loops

Provides `while` and infinite `loop` constructs, alongside `break`, `continue`, and low-level `jmp` support.

## 6. Functions

Declared with `fn` and terminated via `ret`. Version 1.26.12 introduces a Linear Scan register allocator, `f64` returns via `XMM0`, and struct returns via hidden `SRET` pointers.

## 7. Pointers

Typed as `ptr<T>`, supporting address-of (`&`), dereferencing (`*`), and arithmetic/indexing for `ptr<u8>`.

## 8. Structs

C-compatible layouts with automatic member dereferencing. Functions can return structs of any size by value.

## 9. Arrays

Fixed-size stack arrays are declared using `[N]T`.

## 10. Dynamic Memory

Manual heap allocation is provided through built-in `alloc`, `realloc`, and `free` functions.

## 11. Constants and Enumerations

Defined via `const` and `enum` keywords respectively.

## 12. Modules and Standard Library

Modules are imported via `import` (automatically pulling in symbols like `struct`, `enum`, and `const`). Version 1.26.12 includes standard modules: `console`, `io`, `mem`, `string`, and `math`.

Example:

```loom
module main

import console
import string
import math
import io

fn main() -> i64 {
    s: Str = string.from_cstr("  42  ")
    ok: i64 = 0
    val: i64 = string.parse_i64(&s, &ok)
    if ok == 1 {
        console.print_int(math.pow_i64(val, 2)) // 1764
    }
    ret 0
}
```

## 13. What's Next

Roadmap includes expanded numeric casting in version **1.27** and a self-hosting compiler written in LOOM targeted for **2.xx.xx**.
