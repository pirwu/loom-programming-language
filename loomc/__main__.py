"""LOOM v1.26.15"""

import os
import sys

from .errors import LoomError
from .lexer import Lexer

VERSION = "1.26.15"

def _get_base_dir() -> str:
    if "__compiled__" in globals():
        return __compiled__.containing_dir
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.argv[0]))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def _find_std_dir() -> str:
    base = _get_base_dir()
    candidates = [
        os.path.join(base, "std"),
        os.path.join(base, "..", "std"),
        os.path.join(os.path.dirname(__file__), "..", "std"),
        os.path.join(os.path.dirname(__file__), "std"),
    ]
    for c in candidates:
        if os.path.isdir(c):
            return os.path.abspath(c)
    return os.path.abspath(candidates[0])

def _usage() -> str:
    return (
        "usage: python -m loomc <file.loom> [options]\n"
        "\n"
        "options:\n"
        "  --tokens          print tokens\n"
        "  --ast             print AST\n"
        "  --ir              print IR\n"
        "  -O0, -O1, -O2     optimization level (default: -O0)\n"
        "  -o <file>         output name (without .exe)\n"
        "  -c                only compile (.obj, do not link)\n"
        "  -S                print L-ASM source and keep .lasm\n"
        "  -h, --help        this help\n"
        "  -v                LOOM version\n"
    )

def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)

    if "-v" in args:
        print(f"LOOM {VERSION}")
        return 0

    if not args or "-h" in args or "--help" in args:
        print(_usage(), file=sys.stderr if not args else sys.stdout)
        return 0 if args else 1

    mode = "compile"
    only_compile = False
    print_asm = False
    opt_level = 0
    output: str | None = None
    input_paths: list[str] = []

    i = 0
    while i < len(args):
        a = args[i]
        if a == "--tokens":
            mode = "tokens"
        elif a == "--ast":
            mode = "ast"
        elif a == "--ir":
            mode = "ir"
        elif a == "-O0":
            opt_level = 0
        elif a == "-O1":
            opt_level = 1
        elif a == "-O2":
            opt_level = 2
        elif a == "-c":
            only_compile = True
        elif a == "-S":
            print_asm = True
        elif a == "-o":
            i += 1
            if i >= len(args):
                print("loomc: -o want the argument", file=sys.stderr)
                return 1
            output = args[i]
        elif a.startswith("-"):
            print(f"loomc: do not understand this option {a}", file=sys.stderr)
            return 1
        else:
            input_paths.append(a)
        i += 1

    if not input_paths:
        print(_usage(), file=sys.stderr)
        return 1

    parsed_modules: list[tuple[str, "object"]] = []
    from .parser import Parser
    for path in input_paths:
        try:
            with open(path, "r", encoding="utf-8") as f:
                src = f.read()
        except OSError as e:
            print(f"loomc: do not open {path}: {e}", file=sys.stderr)
            return 1

        try:
            tokens = Lexer(src, path).tokenize()
        except LoomError as e:
            print(e.format(), file=sys.stderr)
            return 1

        if mode == "tokens":
            print(f"=== {path} ===")
            for t in tokens:
                print(t)
            continue

        try:
            module_ast = Parser(tokens, path).parse_module()
        except LoomError as e:
            print(e.format(), file=sys.stderr)
            return 1

        if mode == "ast":
            print(f"=== {path} ===")
            from pprint import pprint
            pprint(module_ast)
            continue

        parsed_modules.append((path, module_ast))

    if mode in ("tokens", "ast"):
        return 0

    # --- imports ---
    std_dir = _find_std_dir()

    already_loaded = set()
    to_load = []

    for path, module_ast in parsed_modules:
        for imp in module_ast.imports:
            if imp not in already_loaded:
                already_loaded.add(imp)
                to_load.append(imp)

    while to_load:
        imp = to_load.pop(0)
        imp_path = os.path.join(std_dir, f"{imp}.loom")
        if not os.path.isfile(imp_path):
            print(f"loomc: cannot find module {imp!r} (looked in {imp_path})", file=sys.stderr)
            return 1
        try:
            with open(imp_path, "r", encoding="utf-8") as f:
                src = f.read()
            tokens = Lexer(src, imp_path).tokenize()
            module_ast = Parser(tokens, imp_path).parse_module()
            parsed_modules.append((imp_path, module_ast))
            for sub_imp in module_ast.imports:
                if sub_imp not in already_loaded:
                    already_loaded.add(sub_imp)
                    to_load.append(sub_imp)
        except (OSError, LoomError) as e:
            print(f"loomc: failed to load {imp}: {e}", file=sys.stderr)
            return 1

    try:
        from .lower import Lower
        ir_module = Lower(input_paths).lower_all(parsed_modules)
        if opt_level >= 1:
            from .ir_opt import optimize_module
            ir_module = optimize_module(ir_module)
    except LoomError as e:
        print(e.format(), file=sys.stderr)
        return 1

    if mode == "ir":
        from .ir_dump import dump_module
        print(dump_module(ir_module))
        return 0

    try:
        from .codegen import Codegen
        codegen = Codegen(ir_module, input_paths)
        lasm_text = codegen.generate_lasm()
        if opt_level >= 2:
            from .asm_opt import optimize_lasm
            lasm_text = optimize_lasm(lasm_text)
    except LoomError as e:
        print(e.format(), file=sys.stderr)
        return 1

    if print_asm:
        print(lasm_text)

    if output is None:
        output = "a"

    exe_path = output + ".exe"

    try:
        from .link import assemble_and_link
        assemble_and_link(
            lasm_text,
            exe_path,
            only_compile=only_compile,
            keep_lasm=print_asm,
        )
    except LoomError as e:
        print(e.format(), file=sys.stderr)
        return 1
    except FileNotFoundError as e:
        print(f"loomc: {e}", file=sys.stderr)
        return 1

    return 0

if __name__ == "__main__":
    sys.exit(main())
