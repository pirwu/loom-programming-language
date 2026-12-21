import os
import shutil
import subprocess
import sys

from .errors import LoomError


def _get_base_dir() -> str:
    if "__compiled__" in globals():
        return __compiled__.containing_dir
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.argv[0]))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _find_tool(exe_name: str, extra_candidates: list[str]) -> str:
    base = _get_base_dir()
    local_candidates = [
        os.path.join(base, exe_name),
        os.path.join(base, "bin", exe_name),
    ]
    for c in [*local_candidates, *extra_candidates]:
        if os.path.isabs(c):
            if os.path.isfile(c):
                return os.path.abspath(c)
        else:
            p = shutil.which(c)
            if p:
                return p
    raise FileNotFoundError(
        f"{exe_name} not found next to loom.exe or in PATH."
    )


def _find_runtime_obj() -> str | None:
    base = _get_base_dir()
    for c in (
        os.path.join(base, "runtimel.obj"),
        os.path.join(base, "runtime", "runtimel.obj"),
        os.path.join(os.path.dirname(__file__), "..", "runtime", "runtimel.obj"),
    ):
        if os.path.isfile(c):
            return os.path.abspath(c)
    return None


def assemble_and_link(lasm_text: str, output_path: str,
                      only_compile: bool = False,
                      keep_lasm: bool = False) -> None:
    lasm = _find_tool("lasm.exe", [
        "lasm",
        r"C:\Program Files\L-ASM\lasm.exe",
        r"C:\L-ASM\lasm.exe",
    ])

    base = os.path.splitext(output_path)[0]
    asm_path = base + ".lasm"
    obj_path = base + ".obj"
    with open(asm_path, "w", encoding="utf-8") as f:
        f.write(lasm_text)

    r = subprocess.run(
        [lasm, "-c", asm_path, "-o", obj_path],
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        raise LoomError(r.stderr.strip() or r.stdout.strip() or "lasm failed")

    if only_compile:
        if not keep_lasm:
            try:
                os.remove(asm_path)
            except OSError:
                pass
        return

    llink = _find_tool("llink.exe", [
        "llink",
        r"C:\Program Files\L-ASM\llink.exe",
        r"C:\L-ASM\llink.exe",
    ])

    runtime_obj = _find_runtime_obj()
    if runtime_obj is None:
        raise LoomError(
            "runtimel obj not found (expected runtimel.obj or runtime/runtimel.obj)",
            "<link>", 0, 0
        )

    cmd = [llink, obj_path, runtime_obj, "-o", output_path,
           "-lmsvcrt", "-lkernel32"]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise LoomError(r.stderr.strip() or r.stdout.strip() or "llink failed")

    if not keep_lasm:
        for tmp_file in (asm_path, obj_path):
            try:
                os.remove(tmp_file)
            except OSError:
                pass
