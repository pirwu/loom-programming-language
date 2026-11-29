from __future__ import annotations

import os
import shutil
import subprocess
import sys

from .errors import LoomError

CC_CANDIDATES = [
    "gcc", "cc", "clang",
    r"C:\msys64\ucrt64\bin\gcc.exe",
    r"C:\msys64\mingw64\bin\gcc.exe",
    r"C:\Program Files\mingw64\bin\gcc.exe",
    r"C:\Program Files (x86)\mingw64\bin\gcc.exe",
    r"C:\mingw64\bin\gcc.exe",
    r"C:\mingw32\bin\gcc.exe",
]

def _find_cc() -> str:
    for c in CC_CANDIDATES:
        if os.path.isabs(c):
            if os.path.exists(c):
                return c
        else:
            p = shutil.which(c)
            if p:
                return p
    raise FileNotFoundError(
        "MinGW gcc not found. Download MSYS2 or MinGW-w64 and add gcc in PATH."
    )

def _get_base_dir() -> str:
    """Возвращает папку, рядом с которой лежит loom.exe (или корень проекта)."""
    if getattr(sys, 'frozen', False) or "__compiled__" in globals():
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def _find_runtime_obj() -> str | None:
    """Ищет runtime.obj рядом с loom.exe или в корне проекта."""
    base = _get_base_dir()
    candidates = [
        os.path.join(base, "runtime.obj"),
        os.path.join(base, "runtime", "runtime.obj"),
        os.path.join(os.path.dirname(__file__), "..", "runtime", "runtime.obj"),
    ]
    for c in candidates:
        if os.path.isfile(c):
            return os.path.abspath(c)
    return None

def link(obj_path: str, output_path: str) -> None:
    cc = _find_cc()
    runtime_obj = _find_runtime_obj()
    
    cmd = [cc, "-o", output_path, obj_path]
    
    if runtime_obj:
        cmd.append(runtime_obj)
    else:
        print("loomc: warning: runtime.obj not found, link may fail", file=sys.stderr)
    
    cmd.extend(["-lkernel32", "-lmsvcrt"])
    
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise LoomError(r.stderr.strip() or r.stdout.strip() or "link failed")