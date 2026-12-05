# LOOM

![Loom-Logo](img/loomlogo.png)

A compiled programming language with assembly-like syntax, static typing, and direct compilation to x86-64 machine code.

Current version: **1.26.12 - Release** (also available on Linux x86_64)

## About

LOOM is designed as a language capable of bootstrapping itself. The first version of the compiler is written in Python 3.14.4, generates PE/COFF object files directly, and links via MinGW gcc. In version **2.xx.xx**, the compiler and linker are planned to be rewritten in LOOM itself.

The syntax is intentionally low-level — an assembly-like three-address code with structured blocks. Memory management is manual. There are no hidden allocations, type casts, or calls.

## Example

```loom
module main

import console
import string
import math

struct Point {
    x: i64
    y: i64
}

fn fib(n: i64) -> i64 {
    if n < 2 {
        ret n
    }
    a: i64 = fib(n - 1)
    b: i64 = fib(n - 2)
    ret a + b
}

fn circle_area(r: f64) -> f64 {
    ret math.pi() * r * r
}

fn main() -> i64 {
    p: Point
    p.x = 10
    p.y = 20
    console.print_int(p.x + p.y)
    console.print("\n")
    console.print_int(fib(20))
    console.print("\n")
    console.print_float(circle_area(2.0))

    s: Str = string.from_cstr("Hello, LOOM 1.26.12!")
    console.println(s.p)
    ret 0
}
```

## Quick Start

Requirements:

- Windows 10 or 11, x86-64
- MinGW-w64 gcc in `PATH`
- Python 3.10+ (only if running the compiler from source)

Running the compiler from source:

```text
git clone https://github.com/pirwu/loom-programming-language
cd loom
python -m loomc tests/arith.loom -o arith
arith.exe
```

Running the prebuilt `loom.exe`:

```text
loom tests/arith.loom -o arith
arith.exe
```

> When using the prebuilt `loom.exe`, the `runtime.obj` file must be placed next to `loom.exe` (or in a `runtime/` folder next to it). The `std/` folder must also be located next to `loom.exe`.

## What's Supported

Language constructs:

- Modules, `import`, `export`, multi-file builds with symbol prefixing
- Cross-module sharing of `struct`, `enum`, and `const` declarations
- Functions, recursion, `extern fn`
- Returning large structs by value (`SRET` hidden pointer convention)
- Variables, global variables (`let`)
- Primitive types: `i8`..`i64`, `u8`..`u64`, `f32`..`f64`, `bool`
- Floating-point numbers (`f64`): arithmetic, comparisons, passing and returning via `XMM` registers
- Pointers `ptr<T>`, address-of `&`, dereferencing `*`
- Structures `struct` with C-compatible layout
- Enumerations `enum`
- Constants `const`
- Stack arrays `[N]T`, indexing `p[i]`
- Dynamic memory: `alloc`, `free`, `realloc`
- Control flow: `if`, `else`, `while`, `loop`, `break`, `continue`
- Labels and `jmp`
- Operators: `+ - * / %`, `& | ^ ~ << >>`, `== != < <= > >=`, `&& || !`
- Type casting via `as`, `sizeof(T)`

Standard library (`std/`):

- `console`: `print`, `println`, `print_int`, `print_float`, `write_char`
- `io`: `File` (`file_open`, `file_read`, `file_write`, `file_seek`, `file_tell`, `file_close`), `read_file`, `write_file`, `file_exists`, `delete_file`, `rename_file`, `Reader` (line/column-aware text scanner), `Writer` (auto-growing binary/text buffer with little-endian patching)
- `mem`: `copy`, `move`, `set`, `zero`, `cmp`, `eq`, `alloc_zeroed`, `clone`, `find_byte`, `find_last_byte`, `find_bytes`, `reverse`, unaligned `read_u16/u32/u64` and `write_u16/u32/u64`, `Bytes` slices
- `string`: `Str` slices (`from_cstr`, `from_parts`, `clone`, `to_cstr`), `eq`, `eq_cstr`, `cmp`, `starts_with`, `ends_with`, `contains`, `index_of`, `last_index_of`, `count`, zero-copy `slice`/`trim`, `concat`, `repeat`, `replace`, `to_upper`/`to_lower`, `parse_i64`, `from_i64`, `from_u64`
- `math`: constants (`pi`, `tau`, `e`, `ln2`, `ln10`, `sqrt2`), trigonometry (`sin`, `cos`, `tan`, `asin`, `acos`, `atan`, `atan2`), powers & logs (`sqrt`, `cbrt`, `pow`, `exp`, `log`, `log2`, `log10`, `hypot`), rounding & helpers (`floor`, `ceil`, `round`, `trunc`, `fmod`, `fabs`, `clamp_f64`, `lerp`, `approx_eq`), integer math (`abs_i64`, `pow_i64`, `gcd`, `lcm`)

## What's Not Supported in 1.26.12

- Generics
- Garbage collector
- Closures and lambdas
- Type inference
- Function and operator overloading
- Macros
- Exception handling
- Asynchrony
- Strings as a built-in language primitive (provided via `Str` in `std/string.loom` and `std/io.loom`)
- Runtime array bounds checking
- Loop labels
- Passing structs larger than 8 bytes by value as function arguments (use `ptr<Struct>`)
- Type casting between `i64` and `f64` (planned for 1.27)
- `f32` (single precision) — planned for 1.27

## Performance

`fib(40)` benchmark — 331 million function calls.

```text
cpp        0.4734s   (0.99x)
c          0.4782s   (1.00x)
loom       0.4169s   (0.87x)
nodejs     2.6305s   (5.50x)
python    37.7501s   (78.95x)
```

LOOM v1.26.12 replaces the simple register cache with a full **Linear Scan Register Allocator** featuring **register coalescing**, **Windows x64 ABI callee-saved preservation**, **compare-and-jump fusion**, and **compact 8-bit immediate encoding**.

The compiler does not use LLVM or an assembler. PE/COFF object files are generated manually, and final linking is performed via MinGW gcc, which pulls in the CRT.

## Version History

- **1.26.10** — stable release: integer arithmetic, pointers, structs, `fib(40)` = 2.492s.
- **1.26.11 Pre-Release** — register cache, deferred writes, standard library in LOOM, `fib(40)` = 1.895s.
- **1.26.11 Release** — `f64` support, register cache fixes, `fib(40)` = 0.4973s.
- **1.26.12 Release** — Linear Scan register allocator with coalescing, `SRET` large struct returns, `f64` return via `XMM0`, cross-module type sharing, and full `io`, `mem`, `string`, `math` standard libraries, `fib(40)` = 0.4169s
