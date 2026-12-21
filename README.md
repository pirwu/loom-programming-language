# LOOM

![Loom-Logo](img/loomlogo.png)

A compiled programming language with assembly-like syntax, static typing, and direct compilation to x86-64 machine code — now **100% self-hosted**.

Current version: **2.26.12 - Self-Hosted Release** (BasisX Open Code Foundation)

## About

LOOM is designed as a language capable of bootstrapping itself. Starting with version **2.26.12**, LOOM achieves full self-hosting: the compiler (`llc`), assembler (`lasm`), PE/COFF linker (`llink`), and unified driver (`bolc`) form a standalone native toolchain with zero dependency on Python, LLVM, or MinGW-w64 gcc.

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

    s: Str = string.from_cstr("Hello, LOOM 2.26.12!")
    console.println(s.p)
    ret 0
}
```

## Toolchain (`bolc` 1.0.0)

The standalone distribution includes:

- **`bolc`** (`1.0.0`) — unified compiler driver (`bolc --help`, `bolc --v-loom`, `bolc --v-lasm`)
- **`llc`** (`v2.26.12`) — self-hosted LOOM compiler written in LOOM
- **`lasm`** (`v1.3`) — native x86-64 assembler emitting PE/COFF `.obj` files
- **`llink`** — native PE/COFF linker producing Windows x64 executables directly
- **`std/` & `runtime/`** — standard library modules and native runtime

## Quick Start

Requirements:

- Windows 10 or 11, x86-64 (no Python or external C toolchain required when using `bolc`)

### Using the Prebuilt Toolchain (`bolc`)

Install via `bolc-installer.exe` (adds the toolchain to `PATH`), then compile and run from any directory:

```text
bolc tests/arith.loom -o arith.exe
arith.exe
```

Other driver commands:

```text
bolc main.loom -c                  # Compile to main.obj
bolc main.loom --emit-lasm         # Emit main.lasm assembly
bolc main.lasm -o main.exe         # Assemble and link .lasm directly
bolc gui.loom -luser32 -lgdi32     # Link additional Windows system libraries
```

### Bootstrapping from Source (Python Stage 0)

Python 3.10+ is only needed if bootstrapping Stage 0 from scratch:

```text
git clone https://github.com/pirwu/loom-programming-language
cd loom
python -m loomc tests/arith.loom -o arith
arith.exe
```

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

## What's Not Supported in 2.26.12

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
- Type casting between `i64` and `f64`
- `f32` (single precision)
- Register allocator & TCO in the self-hosted `llc` backend (currently emits unoptimized stack-allocated code; `-O1`/`-O2` optimizations are available in the Python reference compiler and planned for self-hosted `2.27`)

## Performance

### Compilation Speed (`bolc` vs Python `loomc`)

```text
bolc (self-hosted)      ~0.19s   (compile + assemble + link)
python -m loomc         ~0.56s   (compile + link)
```

### Runtime Speed — `fib(40)` Benchmark (331 million function calls)

```text
cpp                     0.4734s   (0.99x)
c                       0.4782s   (1.00x)
loom (Python -O1/-O2)   0.4169s   (0.87x)
loom (self-hosted 2.26) 2.1217s   (unoptimized -O0 baseline)
nodejs                  2.6305s   (5.50x)
python                 37.7501s  (78.95x)
```

## Version History

- **1.26.10** — stable release: integer arithmetic, pointers, structs, `fib(40)` = 2.492s.
- **1.26.11 Pre-Release** — register cache, deferred writes, standard library in LOOM, `fib(40)` = 1.895s.
- **1.26.11 Release** — `f64` support, register cache fixes, `fib(40)` = 0.4973s.
- **1.26.12 Release** — Linear Scan register allocator with coalescing, `SRET` large struct returns, `f64` return via `XMM0`, cross-module type sharing, and full `io`, `mem`, `string`, `math` standard libraries, `fib(40)` = 0.4169s.
- **2.26.12 Self-Hosted Release** — full self-hosted toolchain (`llc` written in LOOM, native `lasm` assembler, native `llink` PE/COFF linker, and `bolc` driver), fixed-point bootstrap verified, ~3x faster build times without Python or GCC.
